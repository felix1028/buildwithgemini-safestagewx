# Deploying SafeStageWX for Free on Render ($0/month)

SafeStageWX runs as a single hardened Docker container on **Render Free Web Service ($0/month, 512 MB RAM)** using a free **Google AI Studio** `GEMINI_API_KEY`—no credit card and no Google Cloud billing required.

## 1. Get a Free Gemini API Key
1. Go to [Google AI Studio](https://aistudio.google.com/apikey).
2. Click **Create API key** (no billing account or credit card needed for the free tier).
3. Copy the key.

## 2. One-Click Deploy with Render Blueprint
1. Click the Blueprint deploy link:
   **[Deploy SafeStageWX to Render](https://render.com/deploy?repo=https://github.com/felix1028/buildwithgemini-safestagewx)**
2. Sign in to Render (GitHub sign-in works out of the box) and confirm the Blueprint from [`render.yaml`](render.yaml).
3. When prompted for environment variables, paste your Google AI Studio key into **`GEMINI_API_KEY`**.
   - Alternatively, you can add or update it later in **Render Dashboard → your `safestagewx` service → Environment → Add Environment Variable** (`GEMINI_API_KEY`).
4. Click **Apply** (or **Create Blueprint**). Render will build the root `Dockerfile` (`python:3.11.11-slim-bookworm`, non-root UID `1000`, port `10000`), verify `/health`, and publish your service at `https://<your-service>.onrender.com`.

### Preconfigured Environment Defaults (`render.yaml`)
- `GOOGLE_GENAI_USE_VERTEXAI=FALSE` (uses free Google AI Studio, never paid Vertex AI)
- `GEMINI_MODEL=gemini-3.5-flash-lite` (optimized for free-tier daily quota)
- `CHAT_RATE_LIMIT_PER_HOUR=20` (per-IP hourly chat cap)
- `CHAT_DAILY_GLOBAL_LIMIT=400` (global daily chat cap to protect your free quota)
- `GEMINI_API_KEY` (`sync: false` — entered securely in Render's Environment setup)

## 3. Free-Tier Notes (Cold Starts & Ephemeral Storage)
- **Cold starts:** Render Free Web Services spin down after **15 minutes of inactivity**. The first request after an idle period takes roughly **30–50 seconds** to wake up; subsequent requests respond normally.
- **Ephemeral SQLite storage:** Local SQLite event safeguard storage lives at `/home/user/data/safestagewx_events.db` inside the container and is **ephemeral** on Render's free tier (records reset when the container restarts, redeploys, or spins down).
- **Memory budget:** Uvicorn is tuned with `--limit-concurrency 32` to stay comfortably within Render's 512 MB RAM ceiling.

## 4. Run Locally (Optional)
Run directly with `uv`:
```bash
cd <repo-root>/event-weather-safeguard
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=your-free-google-ai-studio-key

uv run uvicorn app.fast_api_app:app --host 0.0.0.0 --port 10000
# Open http://localhost:10000
```

Or build and run the hardened container locally with Docker:
```bash
cd <repo-root>
docker build -t safestagewx .
docker run --rm -p 10000:10000 -e GEMINI_API_KEY="your-free-google-ai-studio-key" safestagewx
# Open http://localhost:10000
```

## 5. Clean Up Legacy GCP Cloud Run Services (Optional)
If you previously deployed the legacy Google Cloud Run stack in a GCP project and later re-enable billing, delete any idle `minScale >= 1` services so they do not accrue charges:

```bash
gcloud run services delete <YOUR_SERVICE_NAME> \
  --project=<YOUR_GCP_PROJECT_ID> --region=<YOUR_REGION> --quiet
```
