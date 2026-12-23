# 🛡️ SafeStageWX: Event Weather & Climate Safeguard

> **A zero-cost, mobile-responsive event safety platform and AI assistant that protects U.S. outdoor events (concerts, festivals, athletic events) by combining live NOAA/NWS warning polygons, SPC mesoscale discussions, 15-year Open-Meteo climatology, interactive weather radar, automated evacuation decision math, and a Google ADK + Gemini AI Safety Assistant.**
>
> 🌐 **Live App (Instant-Load GitHub Pages UI):** [https://felix1028.github.io/buildwithgemini-safestagewx/](https://felix1028.github.io/buildwithgemini-safestagewx/)  
> ⚙️ **Live Backend API & Direct UI (Render Free Tier):** [https://safestagewx.onrender.com](https://safestagewx.onrender.com)
>
> 🇺🇸 **United States & National Weather Service (NWS) Scope**: SafeStageWX is built for outdoor venues across the 50 U.S. states and U.S. territories supported by NOAA National Weather Service Weather Forecast Offices (WFOs).

---

<div align="center">

![SafeStageWX Demo](demo.gif)

*SafeStageWX Demo: Real-time NWS Threat Monitoring, Point Forecasts, Egress Decision Math, and Conversational AI Safety Guidance.*

</div>

---

## 📋 Overview & Problem Statement

Outdoor venue operators, event directors, and emergency managers face severe weather hazards—including convective lightning, damaging wind gusts, extreme heat, and severe thunderstorms. **SafeStageWX** eliminates guesswork by fusing real-time National Weather Service (NWS) & Storm Prediction Center (SPC) data and 15-year empirical climatology with deterministic evacuation math and a conversational **Gemini (`gemini-3.5-flash-lite`)** AI Safety Assistant—running completely free on **Render Free Web Service** with **Google AI Studio**.

### Key Capabilities:
- 🇺🇸 **U.S. & NWS Jurisdiction Validation**: Venue setup validates addresses within the 50 U.S. states and U.S. territories served by NOAA/NWS Weather Forecast Offices.
- 🌩️ **Live Threat Monitor & Warning Polygons (≤ 7 Days / Event Day)**: Real-time NWS alerts, interactive RainViewer weather radar overlay, and dynamic Call-to-Action safety banners tailored to active warning types (e.g., hydration for heat, sturdy shelter for lightning/wind).
- 🗓️ **15-Year Climatological Risk Engine (> 7 Days Out)**: Open-Meteo historical archive analysis with P10/P50/P90 temperature envelopes, annual temperature ribbon positioning, rain/wind exceedance odds (including ANSI E1.21 25 mph / 35 mph gusts), and NOAA CPC ENSO (El Niño / La Niña) teleconnections.
- 📖 **NWS Area Forecast Discussion (AFD) & Hazardous Weather Outlook (HWO)**: Live WFO lookup (`properties.cwa`) with plain-English summaries of local meteorologist discussions and multi-day hazard outlooks.
- ⏱️ **Evacuation & Sheltering Decision Tool & Countdown Ring**: Official 3-step decision math ($\text{TET} = (\text{Alert Time} + \text{Walk Time}) \times 1.25$) vs. storm vector speeds to calculate trigger distances, act deadlines, and a real-time SVG countdown ring.
- 📥 **1-Tap Egress Parameter Import & PA Script Broadcast Generator**: Direct import of calculated evacuation parameters into the AI Assistant thread plus ready-to-read stadium PA scripts.
- 📄 **1-Tap EAP PDF Exporter**: Instant client-side generation of branded Emergency Action Plan (EAP) PDF reports via `html2pdf.js`.
- 🤖 **Google ADK + Gemini AI Safety Assistant**: Powered by Google AI Studio (`GOOGLE_GENAI_USE_VERTEXAI=FALSE`, default `gemini-3.5-flash-lite`) with live NWS, SPC, and Open-Meteo tool calling.

---

## 🧱 Zero-Cost Architecture ($0/month)

SafeStageWX pairs an **instant-load GitHub Pages frontend** (`https://felix1028.github.io/buildwithgemini-safestagewx/`) with a single hardened **Render Free Web Service** Docker container (`https://safestagewx.onrender.com`, `python:3.11.11-slim-bookworm`, non-root UID `1000`, port `10000`, tuned for 512 MB RAM) with **no Google Cloud billing or Vertex AI required**. When opened on GitHub Pages, the UI renders immediately and triggers an automatic background `GET /health` warm-up against Render so the backend wakes seamlessly while offline-capable safety tools remain interactive.

| Component | Technology & Purpose |
|---|---|
| ⚡ **Instant-Load Frontend** | **GitHub Pages** (`https://felix1028.github.io/buildwithgemini-safestagewx/`) deployed via [`.github/workflows/deploy-pages.yml`](.github/workflows/deploy-pages.yml) serving `frontend/static/index.html` with automatic background `/health` warm-up. |
| 🚀 **Backend API & Direct UI** | **FastAPI + Uvicorn** container (`event-weather-safeguard/app/fast_api_app.py`) hosted live on **Render Free Web Service** (`https://safestagewx.onrender.com`) with strict CORS (`ALLOW_ORIGINS=https://felix1028.github.io`) and same-origin UI fallback. |
| 🤖 **AI Agent Runtime** | **Google Agent Development Kit (ADK)** connected directly to the **Google AI Studio** free tier (`GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`). |
| 🌦️ **Live Weather & Hazards** | Free public **NOAA / NWS API** (`api.weather.gov` alerts, point forecasts, AFD, HWO) and **NOAA SPC** Mesoscale Discussions (`spc.noaa.gov`). |
| 📊 **Climatology & ENSO** | Free **Open-Meteo Historical Archive API** (15-year empirical climate baselines), **Open-Meteo Geocoding**, and **NOAA CPC ENSO** status feeds. |
| 🗺️ **Radar & Maps** | Embedded **RainViewer** live radar overlay and **OpenStreetMap** venue reference map. |
| 🗄️ **Storage** | Local ephemeral **SQLite** (`/home/user/data/safestagewx_events.db`) for saved event safeguards plus browser `localStorage` for client preferences. |
| 🐳 **Free Hosting** | **GitHub Pages + Render Free Web Service (Docker, $0/month, 512 MB RAM)** via [`.github/workflows/deploy-pages.yml`](.github/workflows/deploy-pages.yml) and [`render.yaml`](render.yaml) — see [DEPLOY_FREE_RENDER.md](DEPLOY_FREE_RENDER.md). |

---

## 🏛️ Application Tabs & Agent Tools

### 1️⃣ **Tab 1: Climatological Summary & Threat Monitor**
- Automatically adapts to the event's date horizon: **Climatological Summary** (> 7 days out) or **Live Threat Monitor** (≤ 7 days / Event Day).
- Displays NWS warning polygons, AFD/HWO plain-English briefs, RainViewer radar, or 15-year temperature ribbons, percentile curves, ENSO phase, and structural wind safeguards.

### 2️⃣ **Tab 2: AI Assistant**
- Conversational safety loop powered by **Google ADK** and **Google AI Studio** (`gemini-3.5-flash-lite`).
- **Registered Tools (`app/agent.py`)**:
  - `calculate_coordinates_and_address`: U.S. geocoding and coordinate lookup.
  - `get_nws_point_forecast`: Date-specific 7-day NWS point forecasts.
  - `get_nws_active_alerts`: Live NWS watches, warnings, and advisories.
  - `get_nws_forecast_discussion`: Local WFO Area Forecast Discussion (AFD) with plain-English summary.
  - `get_nws_hazardous_weather_outlook`: Local WFO Hazardous Weather Outlook (HWO) with plain-English summary.
  - `get_spc_mesoscale_discussions`: NOAA SPC severe convective Mesoscale Discussions with polygon checks.
  - `get_climatological_risk_profile`: 15-year Open-Meteo climate baselines and NOAA CPC ENSO teleconnections.
  - `save_event_safeguard` / `get_event_safeguards`: Local SQLite event safeguard record storage.

### 3️⃣ **Tab 3: Safety Tools & Config**
- **Venue Reference Map & Warning Radius Selector** (10 / 20 / 30 miles).
- **Evacuation Decision Math**:
  $$\text{Total Evacuation Time (TET)} = (\text{Alert Time} + \text{Walk Time}) \times 1.25$$
  Calculates Time Until Arrival (TUA), Trigger Distance, and Decision Deadline (Act Time), with 1-tap import into the AI Assistant.
- **PA Broadcast Generator & EAP PDF Export**: Stadium announcement scripts with 1-tap copy and instant PDF export.

---

## 🚀 Quick Start & Free Deployment

- ⚡ **Live Instant-Load Frontend (GitHub Pages)**: [https://felix1028.github.io/buildwithgemini-safestagewx/](https://felix1028.github.io/buildwithgemini-safestagewx/) — loads immediately with automatic background `/health` warm-up of the Render backend.
- ⚙️ **Live Backend API & Direct UI (Render Free Tier)**: [https://safestagewx.onrender.com](https://safestagewx.onrender.com)
- 🌐 **2-Click GitHub Pages Activation**: In your GitHub repo, go to **Repo Settings → Pages → Source: GitHub Actions**; [`.github/workflows/deploy-pages.yml`](.github/workflows/deploy-pages.yml) deploys `event-weather-safeguard/frontend/static` automatically on pushes to `main`.
- 🚀 **One-Click Deploy Free on Render ($0/month)**: [Deploy to Render](https://render.com/deploy?repo=https://github.com/felix1028/buildwithgemini-safestagewx) — full Render + GitHub Pages guide in [DEPLOY_FREE_RENDER.md](DEPLOY_FREE_RENDER.md).
- 💻 **Run Locally**:
  ```bash
  cd event-weather-safeguard
  cp .env.example .env
  # Add your free Google AI Studio key to .env (GEMINI_API_KEY=...)
  uv run uvicorn app.fast_api_app:app --host 0.0.0.0 --port 10000
  ```
- 🐙 **GitHub Repository**: [https://github.com/felix1028/buildwithgemini-safestagewx](https://github.com/felix1028/buildwithgemini-safestagewx)
- 🎥 **Demo Recording**: [demo_video.webm](demo_video.webm) | [demo.gif](demo.gif)

---

## 🧪 Evaluation Benchmark

**Sample Prompt:**
> *"I am hosting an outdoor event on August 13 at 501 Wilmington Island Road, Savannah, GA with 100 guests. Check active warning polygons, calculate evacuation decision trigger distances for 40 MPH convective storms, and provide recommended safety actions."*

---

## 📄 License & Intellectual Property

Copyright © 2026 felix1028. All Rights Reserved.

This project is licensed under a **Proprietary / Source-Available License**.
- **Permitted**: Public viewing, cloning, and local execution for personal evaluation, peer review, academic study, and hackathon judging (including the Google Cloud / Build with Gemini Challenge).
- **Prohibited**: Unauthorized commercial exploitation, redistribution, hosting as a commercial Software-as-a-Service (SaaS), sublicensing, or creating closed-source derivative products without explicit written authorization from the copyright holder.
- **Safety Advisory**: Provided "AS IS" without warranty. SafeStageWX is an advisory decision-support system and does not replace official National Weather Service (NWS) directives or local emergency management commands.

See the full [LICENSE](LICENSE) file for complete terms and liability disclaimers.
