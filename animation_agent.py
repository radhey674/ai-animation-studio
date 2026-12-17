#!/usr/bin/env python3
"""
Text-to-Animation Video AI Agent
--------------------------------
An autonomous multi-step AI agent that turns a short text idea into a
multi-scene animated video:
  1. Storyboard & Prompt Planner (Gemini): Expands your idea into a cohesive
     visual style and a sequence of animation scene prompts with camera,
     lighting, motion, and audio cues.
  2. Video Generator (Gemini Omni 1.2 Flash): Generates each animated clip
     with synchronized audio using the Google Gen AI SDK.
  3. Video Assembler (FFmpeg): Stitches all generated clips into a final MP4.

Requirements:
  pip install google-genai httpx pydantic
  # Also requires ffmpeg installed on PATH for multi-scene stitching.

Usage:
  export GEMINI_API_KEY="your-api-key"
  python animation_video_agent.py "A tiny clockwork fox exploring a glowing mushroom forest" \
      --style "3D stylized stop-motion animation" \
      --scenes 2 \
      --duration 5 \
      --out fox_animation.mp4
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List

import httpx
from google import genai
from google.genai import types
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Structured Storyboard Schema
# ---------------------------------------------------------------------------

class AnimationScene(BaseModel):
    scene_number: int = Field(description="1-based index of the scene.")
    title: str = Field(description="Short title for the scene.")
    visual_prompt: str = Field(
        description=(
            "Detailed animation prompt including character appearance, "
            "environment, motion, camera movement, lighting, and audio/SFX."
        )
    )


class StoryboardPlan(BaseModel):
    animation_style: str = Field(description="Consistent art/animation style across all scenes.")
    character_bible: str = Field(description="Brief visual description of main subjects to keep consistent.")
    scenes: List[AnimationScene]


# ---------------------------------------------------------------------------
# AI Agent
# ---------------------------------------------------------------------------

class TextToAnimationAgent:
    def __init__(
        self,
        api_key: str | None = None,
        planner_model: str = "gemini-3.5-flash-lite",
        video_model: str = "gemini-omni-1.2-flash",
    ) -> None:
        resolved_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not resolved_key:
            raise ValueError(
                "Missing API key. Set GEMINI_API_KEY (or GOOGLE_API_KEY) in your environment."
            )
        self.client = genai.Client(api_key=resolved_key)
        self.planner_model = planner_model
        self.video_model = video_model

    def plan_storyboard(
        self,
        idea: str,
        style: str,
        num_scenes: int,
    ) -> StoryboardPlan:
        """Step 1: Use Gemini to expand a brief idea into a consistent storyboard."""
        system_instruction = (
            "You are an expert animation director and AI video prompt engineer. "
            "Break the user's idea into a cohesive sequence of short animated scenes. "
            "Every scene prompt MUST repeat key character/style details so visual "
            "continuity holds across clips, and MUST specify camera movement, "
            "lighting, character motion, and sound effects/music (no on-screen text)."
        )

        user_prompt = (
            f"Story idea: {idea}\n"
            f"Target animation style: {style}\n"
            f"Number of scenes: {num_scenes}\n\n"
            "Return a structured storyboard plan."
        )

        response = self.client.models.generate_content(
            model=self.planner_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=StoryboardPlan,
                temperature=0.7,
            ),
        )
        return StoryboardPlan.model_validate_json(response.text)

    def generate_scene_clip(
        self,
        scene: AnimationScene,
        style: str,
        character_bible: str,
        duration_sec: int,
        resolution: str,
        aspect_ratio: str,
        output_path: Path,
    ) -> Path:
        """Step 2: Generate a single animated video clip via Gemini Omni Flash."""
        full_prompt = (
            f"Style: {style}. "
            f"Subject consistency: {character_bible}. "
            f"Scene action: {scene.visual_prompt}"
        )

        interaction = self.client.interactions.create(
            model=self.video_model,
            input=full_prompt,
            response_format={
                "type": "video",
                "delivery": "uri",
                "duration": f"{duration_sec}s",
                "resolution": resolution,
                "aspect_ratio": aspect_ratio,
            },
            store=True,
            timeout=180,
            automatic_continuation=False,
        )

        video_uri = self._extract_video_uri(interaction)
        if not video_uri:
            raise RuntimeError(
                f"Scene {scene.scene_number} did not return a video URI "
                f"(interaction id: {getattr(interaction, 'id', 'unknown')})."
            )

        self._download_video(video_uri, output_path)
        return output_path

    @staticmethod
    def _extract_video_uri(interaction: object) -> str | None:
        outputs = getattr(interaction, "outputs", None) or []
        for item in outputs:
            if getattr(item, "type", None) == "video":
                uri = getattr(item, "uri", None) or getattr(item, "url", None)
                if uri:
                    return uri
        return None

    def _download_video(self, uri: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        # If the URI is a Google Files API resource or signed URL, download via httpx
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
        headers = {"x-goog-api-key": api_key} if "generativelanguage.googleapis.com" in uri else {}
        with httpx.Client(follow_redirects=True, timeout=120) as http:
            resp = http.get(uri, headers=headers)
            resp.raise_for_status()
            dest.write_bytes(resp.content)

    @staticmethod
    def stitch_clips(clip_paths: List[Path], final_output: Path) -> Path:
        """Step 3: Concatenate scene clips into one final MP4 using ffmpeg."""
        if len(clip_paths) == 1:
            final_output.write_bytes(clip_paths[0].read_bytes())
            return final_output

        concat_list = final_output.parent / "concat_list.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve()}'" for p in clip_paths),
            encoding="utf-8",
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            str(final_output),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        concat_list.unlink(missing_ok=True)
        return final_output

    def run(
        self,
        idea: str,
        style: str = "3D stylized Pixar-inspired animation",
        num_scenes: int = 2,
        duration_sec: int = 5,
        resolution: str = "720p",
        aspect_ratio: str = "16:9",
        output_file: str = "animation_output.mp4",
        work_dir: str = "animation_clips",
        dry_run: bool = False,
    ) -> Path | None:
        print(f"[1/3] Planning {num_scenes}-scene storyboard for: {idea!r}")
        plan = self.plan_storyboard(idea=idea, style=style, num_scenes=num_scenes)

        print(f"      Style: {plan.animation_style}")
        print(f"      Characters: {plan.character_bible}")
        for s in plan.scenes:
            print(f"      - Scene {s.scene_number} ({s.title}): {s.visual_prompt}")

        if dry_run:
            plan_path = Path(work_dir) / "storyboard.json"
            plan_path.parent.mkdir(parents=True, exist_ok=True)
            plan_path.write_text(json.dumps(plan.model_dump(), indent=2), encoding="utf-8")
            print(f"\n[Dry Run] Saved storyboard to {plan_path}. Skipping video rendering.")
            return None

        clips_dir = Path(work_dir)
        clips_dir.mkdir(parents=True, exist_ok=True)
        clip_paths: List[Path] = []

        print(f"\n[2/3] Generating {len(plan.scenes)} animated clip(s) via {self.video_model}...")
        for scene in plan.scenes:
            clip_path = clips_dir / f"scene_{scene.scene_number:02d}.mp4"
            print(f"      Rendering Scene {scene.scene_number}: {scene.title}...")
            self.generate_scene_clip(
                scene=scene,
                style=plan.animation_style,
                character_bible=plan.character_bible,
                duration_sec=duration_sec,
                resolution=resolution,
                aspect_ratio=aspect_ratio,
                output_path=clip_path,
            )
            print(f"      Saved -> {clip_path}")
            clip_paths.append(clip_path)

        final_path = Path(output_file)
        print(f"\n[3/3] Assembling final animation -> {final_path}")
        self.stitch_clips(clip_paths, final_path)
        print(f"Done! Final animation saved to: {final_path.resolve()}")
        return final_path


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="AI Agent that turns a text idea into a multi-scene animated video."
    )
    parser.add_argument("idea", help="Text description of the animation story or scene.")
    parser.add_argument(
        "--style",
        default="3D stylized animation, vibrant cinematic lighting",
        help="Animation visual style (e.g. '2D Studio Ghibli anime', 'claymation').",
    )
    parser.add_argument("--scenes", type=int, default=2, help="Number of scenes (1-5).")
    parser.add_argument(
        "--duration",
        type=int,
        default=5,
        help="Duration per scene in seconds (3-15 for Gemini Omni 1.2 Flash).",
    )
    parser.add_argument("--resolution", default="720p", choices=["360p", "720p", "1080p"])
    parser.add_argument("--aspect-ratio", default="16:9", choices=["16:9", "9:16"])
    parser.add_argument("--out", default="animation_output.mp4", help="Output MP4 file path.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only generate and save the storyboard JSON without calling the video model.",
    )

    args = parser.parse_args()
    agent = TextToAnimationAgent()
    agent.run(
        idea=args.idea,
        style=args.style,
        num_scenes=args.scenes,
        duration_sec=args.duration,
        resolution=args.resolution,
        aspect_ratio=args.aspect_ratio,
        output_file=args.out,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())