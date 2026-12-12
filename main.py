import os
import shutil
import tempfile
import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from animation_agent import TextToAnimationAgent

app = FastAPI(title="AI Animation Studio")
app.mount("/static", StaticFiles(directory="static"), name="static")

JOBS = {}
LOCK = threading.Lock()


class GenerateRequest(BaseModel):
    idea: str = Field(min_length=3, max_length=3000)
    api_key: str = Field(min_length=10)
    style: str = "3D stylized animation, vibrant cinematic lighting"
    scenes: int = Field(default=2, ge=1, le=5)
    duration: int = Field(default=5, ge=3, le=15)
    resolution: str = "720p"
    aspect_ratio: str = "16:9"


def run_job(job_id: str, data: GenerateRequest):
    work = Path(tempfile.mkdtemp(prefix=f"animation_{job_id}_"))
    try:
        agent = TextToAnimationAgent(api_key=data.api_key)
        with LOCK:
            JOBS[job_id]["status"] = "planning"
            JOBS[job_id]["message"] = "Creating storyboard…"

        plan = agent.plan_storyboard(data.idea, data.style, data.scenes)
        with LOCK:
            JOBS[job_id]["storyboard"] = plan.model_dump()
            JOBS[job_id]["status"] = "rendering"

        clips = []
        for idx, scene in enumerate(plan.scenes):
            clip = work / f"scene_{scene.scene_number:02d}.mp4"
            with LOCK:
                JOBS[job_id]["message"] = f"Rendering scene {scene.scene_number} of {len(plan.scenes)}: {scene.title}"
                JOBS[job_id]["progress"] = int(idx / len(plan.scenes) * 85) + 10
            agent.generate_scene_clip(
                scene=scene,
                style=plan.animation_style,
                character_bible=plan.character_bible,
                duration_sec=data.duration,
                resolution=data.resolution,
                aspect_ratio=data.aspect_ratio,
                output_path=clip,
            )
            clips.append(clip)

        if len(clips) > 1 and shutil.which("ffmpeg") is None:
            raise RuntimeError("FFmpeg is required to join multiple scenes. Install FFmpeg on the server.")
        output = work / "ai_animation.mp4"
        with LOCK:
            JOBS[job_id]["message"] = "Combining scenes into the final MP4…"
            JOBS[job_id]["progress"] = 95
        agent.stitch_clips(clips, output)

        # Keep the finished file in a persistent app output directory.
        out_dir = Path("outputs")
        out_dir.mkdir(exist_ok=True)
        final_file = out_dir / f"{job_id}.mp4"
        shutil.copy2(output, final_file)
        with LOCK:
            JOBS[job_id]["status"] = "complete"
            JOBS[job_id]["message"] = "Your animation is ready."
            JOBS[job_id]["progress"] = 100
            JOBS[job_id]["download"] = f"/api/jobs/{job_id}/video"
    except Exception as exc:
        with LOCK:
            JOBS[job_id]["status"] = "error"
            JOBS[job_id]["message"] = str(exc)
    finally:
        shutil.rmtree(work, ignore_errors=True)


@app.get("/")
def home():
    return FileResponse("static/index.html")


@app.post("/api/jobs")
def create_job(data: GenerateRequest):
    if data.resolution not in {"360p", "720p", "1080p"}:
        raise HTTPException(400, "Unsupported resolution")
    if data.aspect_ratio not in {"16:9", "9:16"}:
        raise HTTPException(400, "Unsupported aspect ratio")
    job_id = uuid.uuid4().hex
    with LOCK:
        JOBS[job_id] = {
            "status": "queued", "message": "Your job is queued…",
            "progress": 0, "storyboard": None, "download": None
        }
    threading.Thread(target=run_job, args=(job_id, data), daemon=True).start()
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    with LOCK:
        job = JOBS.get(job_id)
        if not job:
            raise HTTPException(404, "Job not found. The server may have restarted.")
        return dict(job)


@app.get("/api/jobs/{job_id}/video")
def get_video(job_id: str):
    path = Path("outputs") / f"{job_id}.mp4"
    if not path.exists():
        raise HTTPException(404, "Video is not ready.")
    return FileResponse(path, media_type="video/mp4", filename="ai_animation.mp4")
