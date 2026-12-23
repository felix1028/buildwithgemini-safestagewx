# Deploying SafeStageWX for Free on Hugging Face Spaces ($0/month)

SafeStageWX runs as a single hardened Docker container on **Hugging Face Spaces (Free CPU Basic: 2 vCPU, 16 GB RAM)** using a free **Google AI Studio** `GEMINI_API_KEY`—no credit card and no Google Cloud billing required.

## 1. Get a Free Gemini API Key
1. Go to [Google AI Studio](https://aistudio.google.com/apikey).
2. Click **Create API key** (no billing account or credit card needed for the free tier).
3. Copy the key.

## 2. Create Your Hugging Face Space
1. Go to [huggingface.co/new-space](https://huggingface.co/new-space).
2. Name it (e.g. `safestagewx`).
3. Choose **Docker** as the Space SDK (select the **Blank** template).
4. Choose **CPU basic (2 vCPU · 16 GB) — Free** hardware.
5. Click **Create Space**.

## 3. Add Your API Key as a Space Secret
In your new Space:
1. Open **Settings → Variables and secrets → New secret**.
2. Set Name: `GEMINI_API_KEY` and Value: your Google AI Studio key.
3. *(Optional)* Add plain **Variables** if you want to customize defaults:
   - `GEMINI_MODEL`: `gemini-3.5-flash-lite` (default, optimized for the free daily quota)
   - `CHAT_RATE_LIMIT_PER_HOUR`: `20` (per-IP hourly chat cap to protect your free quota)

> **Note:** Local SQLite event storage lives at `/home/user/data/safestagewx_events.db` inside the container and is ephemeral on free Spaces (reset when the Space rebuilds or sleeps).

## 4. Push to Hugging Face Spaces (Avoiding Binary History Rejections)

Hugging Face Hub rejects pushes whose git history contains large un-LFS'd binary blobs (such as earlier commits containing `demo_video.webm` or `demo.gif`). Simply deleting those files in a new commit does **not** remove them from git history, so a plain `git push hf main` will be rejected.

Use **one** of the two clean deployment methods below from `<repo-root>`:

### Option A (Recommended): Push a Clean Orphan Deploy Branch
This creates a single-commit deploy snapshot with no binary history, pushes it to Hugging Face Spaces, and leaves your local `main` branch untouched:

```bash
cd <repo-root>

# Add your Hugging Face Space remote once (replace YOUR_HF_USERNAME)
git remote add hf https://huggingface.co/spaces/YOUR_HF_USERNAME/safestagewx

# Create a history-free orphan branch and exclude large demo binaries
git checkout --orphan hf-deploy
git rm -rf --ignore-unmatch demo.gif demo_video.webm '**/*.gif' '**/*.webm'
git commit -m "Deploy SafeStageWX to Hugging Face Spaces"

# Force-push the clean snapshot to the Space (use an HF Write Access Token as password)
git push --force hf hf-deploy:main

# Return to your normal branch and remove the temporary deploy branch
git checkout main
git branch -D hf-deploy
```

### Option B: Upload Directly with the Hugging Face CLI
If you have `huggingface_hub` installed (`uv tool install huggingface_hub` or `pip install -U huggingface_hub`), you can upload the working tree directly without pushing git history:

```bash
cd <repo-root>
hf auth login

hf upload YOUR_HF_USERNAME/safestagewx . \
  --repo-type space \
  --exclude ".git/*" \
  --exclude ".venv/*" \
  --exclude "**/.venv/*" \
  --exclude "**/.adk/*" \
  --exclude "**/*.db" \
  --exclude "**/*.sqlite*" \
  --exclude "**/.env*" \
  --exclude "*.webm" \
  --exclude "*.gif" \
  --exclude "**/*.webm" \
  --exclude "**/*.gif"
```

Hugging Face automatically detects the root `Dockerfile` and `README.md` (`sdk: docker`, `app_port: 7860`), builds the lean `python:3.11.11-slim-bookworm` container as non-root UID `1000`, and serves SafeStageWX at:
`https://YOUR_HF_USERNAME-safestagewx.hf.space`

## 5. Run Locally (Optional)
```bash
cd <repo-root>/event-weather-safeguard
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=your-free-google-ai-studio-key

uv run uvicorn app.fast_api_app:app --host 0.0.0.0 --port 7860
# Open http://localhost:7860
```

Or build and run the hardened container locally with Docker:
```bash
cd <repo-root>
docker build -t safestagewx .
docker run --rm -p 7860:7860 -e GEMINI_API_KEY="your-free-google-ai-studio-key" safestagewx
```

## 6. Clean Up Legacy GCP Cloud Run Services (Optional)
If you previously deployed the legacy Google Cloud Run stack in a GCP project and later re-enable billing, delete any idle `minScale >= 1` services so they do not accrue charges:

```bash
gcloud run services delete <YOUR_SERVICE_NAME> \
  --project=<YOUR_GCP_PROJECT_ID> --region=<YOUR_REGION> --quiet
```
