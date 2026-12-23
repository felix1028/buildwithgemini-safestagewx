# Deploying SafeStageWX for Free on Render + GitHub Pages ($0/month)

SafeStageWX runs completely free (**$0/month**) with a two-part architecture that eliminates the blank cold-start wait on Render's free tier:

- **Instant-Load Static Frontend (GitHub Pages):** [`https://felix1028.github.io/buildwithgemini-safestagewx/`](https://felix1028.github.io/buildwithgemini-safestagewx/) loads immediately from GitHub's CDN and automatically triggers a background `GET /health` warm-up against the Render backend.
- **Live API & Fallback UI Backend (Render Free Web Service):** [`https://safestagewx.onrender.com`](https://safestagewx.onrender.com) runs as a single hardened Docker container (**512 MB RAM**) using a free **Google AI Studio** `GEMINI_API_KEY`—no credit card and no Google Cloud billing required.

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
- `ALLOW_ORIGINS=https://felix1028.github.io` (strict CORS allowlist for the GitHub Pages frontend, with credentials disabled)
- `CHAT_RATE_LIMIT_PER_HOUR=20` (per-IP hourly chat cap)
- `CHAT_DAILY_GLOBAL_LIMIT=400` (global daily chat cap to protect your free quota)
- `GEMINI_API_KEY` (`sync: false` — entered securely in Render's Environment setup)

## 3. Instant-Load Frontend on GitHub Pages (2-Click Activation)
The static UI in `event-weather-safeguard/frontend/static` is deployed automatically by [`.github/workflows/deploy-pages.yml`](.github/workflows/deploy-pages.yml) whenever static files or the workflow change on `main` (or via manual **workflow_dispatch**).

To enable GitHub Pages on the repository (2 clicks):
1. Open **Repo Settings → Pages**.
2. Under **Build and deployment → Source**, select **GitHub Actions**.

Once enabled, the workflow publishes the live static frontend to [`https://felix1028.github.io/buildwithgemini-safestagewx/`](https://felix1028.github.io/buildwithgemini-safestagewx/):
- **Automatic Background `/health` Warm-Up:** On page load, the frontend immediately calls `GET https://safestagewx.onrender.com/health` in the background to wake the Render free-tier container while all client-side tools (venue setup, Evacuation Decision Calculator, PA Script Generator) remain immediately interactive.
- **Seamless Cold-Start Recovery:** If Render is waking from idle (>1.5s), a subtle non-blocking status pill appears and pending weather/AI requests automatically wait or retry once `/health` reports `200 OK`.
- **Same-Origin Support:** Opening [`https://safestagewx.onrender.com`](https://safestagewx.onrender.com) or `http://localhost:10000` directly continues talking same-origin with no extra configuration.

## 4. Free-Tier Notes (Cold Starts & Ephemeral Storage)
- **Cold starts:** Render Free Web Services spin down after **15 minutes of inactivity** (~30–50 seconds to wake on the first request). Serving the UI from **GitHub Pages** lets visitors interact with the app immediately while the background `/health` ping wakes the Render API.
- **Ephemeral SQLite storage:** Local SQLite event safeguard storage lives at `/home/user/data/safestagewx_events.db` inside the container and is **ephemeral** on Render's free tier (records reset when the container restarts, redeploys, or spins down).
- **Memory budget:** Uvicorn is tuned with `--limit-concurrency 32` to stay comfortably within Render's 512 MB RAM ceiling.

## 5. Run Locally (Optional)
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

## 6. Clean Up Legacy GCP Cloud Run Services (Optional)
If you previously deployed the legacy Google Cloud Run stack in a GCP project and later re-enable billing, delete any idle `minScale >= 1` services so they do not accrue charges:

```bash
gcloud run services delete <YOUR_SERVICE_NAME> \
  --project=<YOUR_GCP_PROJECT_ID> --region=<YOUR_REGION> --quiet
```
