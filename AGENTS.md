# SafeStageWX Agent Workspace Instructions

This file contains key environment and Git authentication instructions for Antigravity AI agents pairing in this repository.

## Git Configuration & Authentication
*   **Active Identity**: felix1028 (`felix1028`)
*   **Git User Config**:
    *   Name: `felix1028`
    *   Email: `felix1028@users.noreply.github.com`
*   **Authentication Method**: SSH key-based authentication (`git@github.com:felix1028/buildwithgemini-safestagewx.git`).
    *   The SSH private key is configured on this machine (`~/.ssh/id_rsa`).
    *   Always use the SSH remote URL (`git@github...`) for git pushes rather than HTTPS.

## Project Running Details
*   **Hosting**: Single-container FastAPI + Google ADK app targeting Render Free Web Service (`$0/month`, 512 MB RAM, Docker runtime via `render.yaml`, `PORT=10000`, `GOOGLE_GENAI_USE_VERTEXAI=FALSE`).
*   **Local Run**: `cd event-weather-safeguard && uv run uvicorn app.fast_api_app:app --host 0.0.0.0 --port 10000` (requires a free Google AI Studio `GEMINI_API_KEY` in `.env` for `/chat`).
