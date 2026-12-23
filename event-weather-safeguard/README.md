# 🛡️ SafeStageWX: Event Weather & Climate Safeguard

> **A zero-cost, mobile-responsive event safety platform and AI assistant that protects outdoor events (concerts, festivals, athletic events) by combining live NWS warning polygons, SPC mesoscale discussions, 15-year Open-Meteo climatology, interactive weather radar, automated evacuation decision math, and a Google ADK + Gemini AI Safety Assistant.**
>
> 🇺🇸 **United States & National Weather Service (NWS) Scope**: SafeStageWX is built exclusively for outdoor venues located within the 50 U.S. states and U.S. territories (Puerto Rico, U.S. Virgin Islands, Guam, American Samoa, Northern Mariana Islands). All live meteorological intelligence—including active warning polygons, convective mesoscale discussions, Area Forecast Discussions (AFDs), and Hazardous Weather Outlooks (HWOs)—is sourced directly from NOAA and the National Weather Service.

---

<div align="center">

![SafeStageWX Demo](../demo.gif)

*SafeStageWX Demo: Real-time NWS Threat Monitoring, Point Forecasts, Egress Decision Math, and Conversational AI Safety Guidance.*

</div>

---

## 📋 Overview & Problem Statement

Outdoor venue operators, event directors, and emergency managers face severe weather hazards—including convective lightning, damaging wind gusts, extreme heat, and severe thunderstorms. **SafeStageWX** eliminates guesswork by fusing real-time National Weather Service (NWS) & Storm Prediction Center (SPC) data and 15-year empirical climatology with deterministic evacuation math and a conversational **Gemini (`gemini-3.5-flash-lite`)** AI Safety Assistant—packaged as a single free-tier Docker container.

### Key Capabilities:
- 🇺🇸 **U.S. & NWS Jurisdiction Enforcement**: Geocoding validation restricts venue setup exclusively to addresses within the 50 U.S. states and U.S. territories supported by NOAA National Weather Service Weather Forecast Offices (WFOs).
- 🌩️ **Live Threat Monitor & Warning Polygons**: Real-time NWS alerts, interactive RainViewer weather radar overlay, and dynamic Call-to-Action safety banners tailored to active warning types (e.g., hydration for heat, sturdy shelter for lightning/wind).
- 🗓️ **Long-Term Climatological Risk Engine (> 7 Days Out)**: 15-year Open-Meteo empirical climate baselines, P10/P50/P90 temperature envelopes, annual climate ribbon positioning, ANSI E1.21 wind exceedance frequencies, and NOAA CPC ENSO (El Niño / La Niña) teleconnections.
- ⚡ **Dynamic Date Horizon Adaptation**: Automatically switches UI modes, navigation tabs, and AI assistant behavior between *Long-Term Climatology* (> 7 days), *7-Day Forecast Window* (1–7 days), and *Tactical Event Day* (Today / 0 days).
- 🚨 **Real-Time Operational Threat Monitoring (Today)**: Synthesizes active NWS warnings, point forecasts, AFDs, HWOs, and SPC Mesoscale Discussions into immediate crowd safety protocols.
- 🤖 **Google ADK + Gemini Safety Assistant**: Runs directly against the free **Google AI Studio** API (`GOOGLE_GENAI_USE_VERTEXAI=FALSE`, default `gemini-3.5-flash-lite`) with zero Google Cloud billing required.
- ⏱️ **Evacuation & Sheltering Decision Tool**: Official 3-step decision math ($\text{TET} = (\text{Alert Time} + \text{Walk Time}) \times 1.25$) vs. storm vector speeds to calculate trigger distances, act deadlines, and a real-time SVG countdown ring.
- 📥 **1-Tap Egress Parameter Import & PA Script Broadcast Generator**: Injects calculated evacuation parameters straight into the AI Assistant thread and provides ready-to-read stadium announcements.
- 📄 **1-Tap EAP PDF Exporter**: Client-side Emergency Action Plan (EAP) PDF export via `html2pdf.js`.

---

## 🧱 Zero-Cost Single-Container Architecture

SafeStageWX runs in one lean, hardened container (`python:3.11.11-slim-bookworm`, non-root UID `1000`, port `10000`, tuned for 512 MB RAM) designed for **Render Free Web Service ($0/month)** and local development:

| Layer | Technology & Integration |
|---|---|
| 🚀 **Web & API Server** | **FastAPI + Uvicorn** (`app/fast_api_app.py`) serving the single-page UI (`frontend/static/index.html`) and JSON endpoints (`/health`, `/chat`, `/api/current-threat`, `/api/afd`, `/api/hwo`, `/api/climatology`, `/feedback`). |
| 🤖 **AI Orchestration** | **Google Agent Development Kit (ADK)** (`app/agent.py`) calling **Google AI Studio** (`GEMINI_API_KEY`, default `gemini-3.5-flash-lite`, `GOOGLE_GENAI_USE_VERTEXAI=FALSE`). |
| 🌦️ **NOAA / NWS Feeds** | Live alerts, point forecasts, Area Forecast Discussions (AFD), Hazardous Weather Outlooks (HWO), SPC Mesoscale Discussions, and CPC ENSO status. |
| 📊 **Climatology & Geocoding** | **Open-Meteo** 15-year historical archive (`app/climatology.py`) and geocoding APIs. |
| 🗄️ **Persistence** | Local **SQLite** database (`/home/user/data/safestagewx_events.db` in Docker; ephemeral on Render Free Web Service) plus client-side `localStorage`. |
| 🐳 **Hosting** | **Render Free Web Service (Docker)** via [`render.yaml`](../render.yaml) — see [DEPLOY_FREE_RENDER.md](../DEPLOY_FREE_RENDER.md). |

---

## 🏛️ Application Architecture & Navigation

### 1️⃣ **Tab 1: Climatological Summary & Threat Monitor**
- **Dynamic Horizon Switching**: Automatically toggles between **Climatological Summary** (for events scheduled $> 7$ days away) and **Threat Monitor** (within the 7-day NWS forecast window or on event day).
- **Climatological Mode (> 7 Days)**:
  - **Annual Temperature Ribbon Chart**: 12-month climate distribution with the target event date pinpointed.
  - **15-Year Percentile Curves**: 10th percentile, median, and 90th percentile daily high and low temperatures.
  - **NOAA CPC ENSO Indicator**: Live ENSO phase tracking (El Niño / La Niña / Neutral) with regional teleconnections.
  - **Precipitation Odds & Structural Wind Frequencies**: Rain day probabilities, downpour odds, and ANSI E1.21 25 mph / 35 mph gust exceedance frequencies.
  - **Site Safeguards Checklist**: Operational mitigations for temporary flooring, heat stress, and stage ballasting.
- **Threat Monitor Mode (≤ 7 Days)**:
  - **Dynamic Call to Action Banner**: Recommends safety actions based on active NWS warning polygons.
  - **Interactive Radar Map**: RainViewer radar centered on venue coordinates with a venue location badge.
  - **Action Cards & WFO Briefs**: Live polygon status indicators, plain-English AFD/HWO summaries, and Lead Time to Shelter.

### 2️⃣ **Tab 2: AI Assistant**
- **Dynamic Date-Horizon Orientation**: Welcome message, status badge, input placeholder, and quick sample prompts adapt to whether the event is > 7 days away, within 7 days, or today.
- **Conversational Safety Loop**: Powered by **Google ADK** and **Google AI Studio** (`gemini-3.5-flash-lite`).
- **Registered Tools (`app/agent.py`)**:
  - `get_climatological_risk_profile`: 15-year empirical climate baselines, percentile ranges, annual ribbon positioning, and NOAA CPC ENSO teleconnections.
  - `get_nws_point_forecast`: Date-specific 7-day NWS point forecasts.
  - `get_nws_active_alerts`: Live severe weather watches, warnings, and advisories.
  - `get_nws_forecast_discussion`: Local WFO Area Forecast Discussion (AFD) with plain-English summary.
  - `get_nws_hazardous_weather_outlook`: Local WFO Hazardous Weather Outlook (HWO) with plain-English summary.
  - `get_spc_mesoscale_discussions`: NOAA SPC technical severe weather boundary analysis with polygon containment checks.
  - `calculate_coordinates_and_address`: U.S. geocoding and coordinate resolution.
  - `save_event_safeguard` / `get_event_safeguards`: Local SQLite event safeguard storage.

### 3️⃣ **Tab 3: Safety Tools & Config**
- **Venue Reference Map**: Interactive OpenStreetMap venue pin and primary sturdy shelter rules.
- **Warning Radius Selector**: Buffer monitoring zone toggle (10 / 20 / 30 miles).
- **Evacuation Decision Math**:
  $$\text{Total Evacuation Time (TET)} = (\text{Alert Time} + \text{Walk Time}) \times 1.25$$
  Calculates Time Until Arrival (TUA), Trigger Distance, and Decision Deadline (Act Time).
- **Import to AI Assistant**: Injects egress parameters straight into the chat assistant.
- **PA Broadcast Generator & EAP PDF Export**: Ready-to-read stadium scripts with 1-tap copy and instant PDF download.

---

## 🛠️ Languages, Frameworks & APIs

- **Backend**: Python 3.11, FastAPI, Uvicorn, Google ADK (`google-adk`), `httpx`, Pydantic, SQLite.
- **Frontend**: Vanilla HTML5, CSS3 (glassmorphism responsive UI), JavaScript (ES6), Chart.js, `html2pdf.js` (`frontend/static/index.html`).
- **Public Weather & Mapping APIs**: NOAA/NWS API (`api.weather.gov`), NOAA SPC (`spc.noaa.gov`), NOAA CPC ENSO feeds, Open-Meteo Historical Archive & Geocoding APIs, RainViewer radar, and OpenStreetMap.
- **Packaging**: Pinned lean dependencies in `requirements-hf.txt` and `pyproject.toml`, single-container Docker builds (`Dockerfile`), and `uv` for local development.

---

## 🚀 Local Setup & Free Deployment

```bash
# 1. Configure free Google AI Studio credentials (no GCP billing required)
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=your-free-google-ai-studio-key

# 2. Run locally with uv
uv run uvicorn app.fast_api_app:app --host 0.0.0.0 --port 10000
# Open http://localhost:10000
```

- 🚀 **One-Click Deploy Free on Render ($0/month)**: [Deploy to Render](https://render.com/deploy?repo=https://github.com/felix1028/buildwithgemini-safestagewx) — see [DEPLOY_FREE_RENDER.md](../DEPLOY_FREE_RENDER.md)
- 🐙 **GitHub Repository**: [https://github.com/felix1028/buildwithgemini-safestagewx](https://github.com/felix1028/buildwithgemini-safestagewx)
- 🎥 **Demo Recording**: [demo_video.webm](../demo_video.webm) | [demo.gif](../demo.gif)

---

## 🧪 Evaluation Benchmark

**Eval Query:**
> *"I am hosting an outdoor event on August 13 at 501 Wilmington Island Road, Savannah, GA with 100 guests. Check active warning polygons, calculate evacuation decision trigger distances for 40 MPH convective storms, and provide recommended safety actions."*

---

## 📄 License & Intellectual Property

Copyright © 2026 felix1028. All Rights Reserved.

This project is licensed under a **Proprietary / Source-Available License**.
- **Permitted**: Public viewing, cloning, and local execution for personal evaluation, peer review, academic study, and hackathon judging (including the Google Cloud / Build with Gemini Challenge).
- **Prohibited**: Unauthorized commercial exploitation, redistribution, hosting as a commercial Software-as-a-Service (SaaS), sublicensing, or creating closed-source derivative products without explicit written authorization from the copyright holder.
- **Safety Advisory**: Provided "AS IS" without warranty. SafeStageWX is an advisory decision-support system and does not replace official National Weather Service (NWS) directives or local emergency management commands.

See the full [LICENSE](LICENSE) file for complete terms and liability disclaimers.
