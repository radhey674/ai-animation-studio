# AI Animation Studio — Website + Android-installable PWA

This project is a responsive website that can also be installed on Android from a supported browser as a Progressive Web App (PWA). It uses the original Python animation agent.

## Run locally

Requirements: Python 3.10+, FFmpeg, and Gemini video-model access.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload
```

Open http://localhost:8000.

Enter your Gemini API key in the app when generating. It is sent to the backend for that job and is not intentionally persisted. For a public deployment, use HTTPS and consider adding authentication, rate limits, and secure secret handling before sharing it with others.

## Install on Android

1. Deploy this app to a public HTTPS host.
2. Open its URL in Chrome on Android.
3. Use the browser menu → **Install app** or **Add to Home screen**.

This creates an installable PWA shortcut/app experience. It is not a Play Store APK/native Android package.

## Deploy with Docker

```bash
docker build -t ai-animation-studio .
docker run --rm -p 8000:8000 ai-animation-studio
```

For production, use persistent storage for generated videos and a job queue/worker. The starter keeps job status in memory and is intended as a simple single-instance deployment.


## Deploy to Render (HTTPS)

1. Create a GitHub repository and upload the contents of this project folder.
2. Sign in to Render and choose **New → Blueprint**.
3. Connect the GitHub repository containing `render.yaml`.
4. Review the service settings and deploy.
5. Render will provide an `https://<service-name>.onrender.com` address. Open it on Android Chrome and choose **Install app** / **Add to Home screen**.

This project includes `render.yaml` and a Dockerfile; the Docker image installs FFmpeg for multi-scene stitching. Render's free services can spin down when idle and may restart; treat this as a starter deployment rather than production-grade storage for generated videos.
