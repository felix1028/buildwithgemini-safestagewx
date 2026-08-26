# SafeStageWX Agent Workspace Instructions

This file contains key environment and Git authentication instructions for Antigravity AI agents pairing in this repository.

## Git Configuration & Authentication
*   **Active Identity**: felix1028 (`felix1028`)
*   **Git User Config**:
    *   Name: `felix1028`
    *   Email: `felix1028@users.noreply.github.com`
*   **Authentication Method**: SSH key-based authentication (`git@github.com:felix1028/buildwithgemini-safestagewx.git`).
    *   The SSH private key is located at `~/.ssh/id_rsa` on `local workstation`.
    *   Always use the SSH remote URL (`git@github...`) for git pushes rather than HTTPS.

## Project Running Details
*   **GCP Project**: `safestagewx`
*   **GCS Bucket**: `safestagewx-static-assets`
*   **Local Backend Port**: `8080` (runs the agent via `uvx google-agents-cli playground` or `uv run agents-cli playground`)
*   **Local Frontend Port**: `8081` (runs the custom frontend proxy via `uv run python3 frontend/main.py`)
