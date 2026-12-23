# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unified, zero-GCP-billing FastAPI server for SafeStageWX.

Serves the mobile-first SafeStageWX web interface, cached NOAA/NWS & climatology
API endpoints, and the in-process Google ADK Gemini Safety Assistant from a single
container (ready for Render Free Web Service, Docker, or local dev).
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import datetime
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from google.adk.runners import Runner
from google.genai import types

# Ensure free-tier Google AI Studio default BEFORE loading .env so a stale .env
# cannot silently re-enable paid Vertex AI unless explicitly set in the host env.
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "FALSE")
load_dotenv(override=False)

from app.agent import (  # noqa: E402
    DEFAULT_GEMINI_MODEL,
    US_COUNTRY_CODES,
    fetch_nws_points,
    is_valid_cwa,
    is_valid_nws_url,
    is_valid_product_id,
    summarize_afd_plain_english,
    summarize_hwo_plain_english,
)
from app.app_utils import services  # noqa: E402
from app.app_utils.typing import ChatRequest, EventContext, Feedback  # noqa: E402
from app.climatology import (  # noqa: E402
    USER_AGENT,
    close_http_client,
    get_climatology_full_report,
    get_http_client,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("safestagewx")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "frontend", "static")

# Max POST body size (32 KB) to prevent payload / RAM abuse.
MAX_POST_BODY_BYTES = 32 * 1024

# In-memory LRU TTL cache for NWS endpoints (default 10 min).
NWS_CACHE_MAX = 256
NWS_CACHE_TTL_SECONDS = int(os.environ.get("NWS_CACHE_TTL_SECONDS", "600"))
_NWS_CACHE: collections.OrderedDict[
    tuple[Any, ...], tuple[float, dict[str, Any]]
] = collections.OrderedDict()

# In-memory LRU TTL cache for /api/geocode (256 entries, 24h TTL).
GEOCODE_CACHE_MAX = 256
GEOCODE_CACHE_TTL_SECONDS = 86400
_GEOCODE_CACHE: collections.OrderedDict[
    str, tuple[float, dict[str, Any]]
] = collections.OrderedDict()
_NOMINATIM_LOCK = asyncio.Lock()
_LAST_NOMINATIM_TS = 0.0

# Bounded sliding-window rate limiters.
MAX_RATE_BUCKETS = 2048
CHAT_RATE_LIMIT_PER_HOUR = int(os.environ.get("CHAT_RATE_LIMIT_PER_HOUR", "20"))
CHAT_DAILY_GLOBAL_LIMIT = int(os.environ.get("CHAT_DAILY_GLOBAL_LIMIT", "400"))
API_RATE_LIMIT_PER_MINUTE = int(os.environ.get("API_RATE_LIMIT_PER_MINUTE", "60"))

_CHAT_RATE_BUCKETS: collections.OrderedDict[
    str, collections.deque[float]
] = collections.OrderedDict()
_CHAT_GLOBAL_BUCKET: collections.deque[float] = collections.deque()
_API_RATE_BUCKETS: collections.OrderedDict[
    str, collections.deque[float]
] = collections.OrderedDict()

# Bounded ADK session tracker (max 100 sessions, 30-min idle TTL, 12-turn cap).
MAX_ACTIVE_SESSIONS = 100
SESSION_IDLE_TTL_SECONDS = 1800
MAX_SESSION_TURNS = 12
_ACTIVE_SESSIONS: collections.OrderedDict[str, dict[str, Any]] = collections.OrderedDict()
_SESSION_LOCK = asyncio.Lock()

# Strict Content Security Policy (served directly on Render; disallow external framing).
CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: blob:; "
    "connect-src 'self' https://safestagewx.onrender.com; "
    "frame-src https://www.rainviewer.com https://www.openstreetmap.org; "
    "frame-ancestors 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


def _cache_get(key: tuple[Any, ...]) -> dict[str, Any] | None:
    entry = _NWS_CACHE.get(key)
    if entry is None:
        return None
    ts, value = entry
    if (time.monotonic() - ts) >= NWS_CACHE_TTL_SECONDS:
        _NWS_CACHE.pop(key, None)
        return None
    _NWS_CACHE.move_to_end(key)
    return value


def _cache_set(key: tuple[Any, ...], value: dict[str, Any]) -> None:
    now = time.monotonic()
    expired = [
        k for k, (ts, _) in _NWS_CACHE.items()
        if (now - ts) >= NWS_CACHE_TTL_SECONDS
    ]
    for k in expired:
        _NWS_CACHE.pop(k, None)
    while len(_NWS_CACHE) >= NWS_CACHE_MAX and key not in _NWS_CACHE:
        _NWS_CACHE.popitem(last=False)
    _NWS_CACHE[key] = (now, value)
    _NWS_CACHE.move_to_end(key)


def _geocode_cache_get(key: str) -> dict[str, Any] | None:
    entry = _GEOCODE_CACHE.get(key)
    if entry is None:
        return None
    ts, value = entry
    if (time.monotonic() - ts) >= GEOCODE_CACHE_TTL_SECONDS:
        _GEOCODE_CACHE.pop(key, None)
        return None
    _GEOCODE_CACHE.move_to_end(key)
    return value


def _geocode_cache_set(key: str, value: dict[str, Any]) -> None:
    now = time.monotonic()
    expired = [
        k for k, (ts, _) in _GEOCODE_CACHE.items()
        if (now - ts) >= GEOCODE_CACHE_TTL_SECONDS
    ]
    for k in expired:
        _GEOCODE_CACHE.pop(k, None)
    while len(_GEOCODE_CACHE) >= GEOCODE_CACHE_MAX and key not in _GEOCODE_CACHE:
        _GEOCODE_CACHE.popitem(last=False)
    _GEOCODE_CACHE[key] = (now, value)
    _GEOCODE_CACHE.move_to_end(key)


def _client_ip(request: Request) -> str:
    """Extracts client IP using the rightmost X-Forwarded-For hop (Render/reverse-proxy safe)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if hops:
            return hops[-1]
    return request.client.host if request.client else "unknown"


def _prune_rate_buckets(
    buckets: collections.OrderedDict[str, collections.deque[float]],
    now: float,
    window: float,
) -> None:
    empty_keys = []
    for k, dq in buckets.items():
        while dq and (now - dq[0]) > window:
            dq.popleft()
        if not dq:
            empty_keys.append(k)
    for k in empty_keys:
        buckets.pop(k, None)


def _check_sliding_bucket(
    buckets: collections.OrderedDict[str, collections.deque[float]],
    ip: str,
    limit: int,
    window: float,
    record: bool = True,
) -> tuple[bool, int]:
    """Checks a bounded OrderedDict per-IP sliding window rate limiter."""
    if limit <= 0:
        return True, 0
    now = time.monotonic()
    bucket = buckets.get(ip)
    if bucket is not None:
        while bucket and (now - bucket[0]) > window:
            bucket.popleft()
        if len(bucket) >= limit:
            buckets.move_to_end(ip)
            retry_after = max(1, int(window - (now - bucket[0])))
            return False, retry_after
        if record:
            bucket.append(now)
            buckets.move_to_end(ip)
        return True, 0

    if record:
        if len(buckets) >= MAX_RATE_BUCKETS:
            _prune_rate_buckets(buckets, now, window)
            while len(buckets) >= MAX_RATE_BUCKETS:
                buckets.popitem(last=False)
        dq: collections.deque[float] = collections.deque([now])
        buckets[ip] = dq
    return True, 0


def _check_chat_rate_limit(ip: str) -> tuple[bool, int, str]:
    """Checks both per-IP hourly and global daily /chat rate limits.

    Returns (allowed, retry_after_seconds, scope).
    """
    now = time.monotonic()
    day_window = 86400.0
    hour_window = 3600.0

    # Check global daily limit first (without recording yet).
    if CHAT_DAILY_GLOBAL_LIMIT > 0:
        while _CHAT_GLOBAL_BUCKET and (now - _CHAT_GLOBAL_BUCKET[0]) > day_window:
            _CHAT_GLOBAL_BUCKET.popleft()
        if len(_CHAT_GLOBAL_BUCKET) >= CHAT_DAILY_GLOBAL_LIMIT:
            retry_after = max(1, int(day_window - (now - _CHAT_GLOBAL_BUCKET[0])))
            return False, retry_after, "global"

    # Check per-IP hourly limit without recording yet.
    allowed, retry_after = _check_sliding_bucket(
        _CHAT_RATE_BUCKETS, ip, CHAT_RATE_LIMIT_PER_HOUR, hour_window, record=False
    )
    if not allowed:
        return False, retry_after, "ip"

    # Both passed — record hit in both buckets.
    if CHAT_DAILY_GLOBAL_LIMIT > 0:
        _CHAT_GLOBAL_BUCKET.append(now)
    _check_sliding_bucket(
        _CHAT_RATE_BUCKETS, ip, CHAT_RATE_LIMIT_PER_HOUR, hour_window, record=True
    )
    return True, 0, ""


def _check_api_rate_limit(request: Request) -> JSONResponse | None:
    """Enforces per-IP 60 req/min rate limit on /api/* and /feedback routes."""
    ip = _client_ip(request)
    allowed, retry_after = _check_sliding_bucket(
        _API_RATE_BUCKETS, ip, API_RATE_LIMIT_PER_MINUTE, 60.0, record=True
    )
    if not allowed:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={
                "status": "error",
                "reason": "Too many requests. Please slow down and try again shortly.",
            },
        )
    return None


def _has_llm_credentials() -> bool:
    if os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").lower() == "true":
        return True
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def _sanitize_log_value(val: Any) -> Any:
    if isinstance(val, str):
        return val.replace("\r", " ").replace("\n", " ")
    return val


async def _prepare_user_session(
    session_service: Any, app_name: str, user_id: str, session_id: str
) -> None:
    """Enforces max active sessions, 30-min idle TTL, and 12-turn session resets."""
    now = time.monotonic()
    to_delete: list[tuple[str, str]] = []

    async with _SESSION_LOCK:
        # 1. Evict expired idle sessions.
        expired_sids = [
            sid
            for sid, meta in _ACTIVE_SESSIONS.items()
            if (now - meta["last_active"]) >= SESSION_IDLE_TTL_SECONDS
        ]
        for sid in expired_sids:
            meta = _ACTIVE_SESSIONS.pop(sid)
            to_delete.append((meta["user_id"], sid))

        # 2. Reset current session if it reached MAX_SESSION_TURNS.
        current = _ACTIVE_SESSIONS.get(session_id)
        if current is not None:
            if current["turns"] >= MAX_SESSION_TURNS:
                to_delete.append((current["user_id"], session_id))
                current["turns"] = 0
            current["last_active"] = now
            current["turns"] += 1
            _ACTIVE_SESSIONS.move_to_end(session_id)
        else:
            # 3. Evict LRU session if at capacity.
            while len(_ACTIVE_SESSIONS) >= MAX_ACTIVE_SESSIONS:
                old_sid, old_meta = _ACTIVE_SESSIONS.popitem(last=False)
                to_delete.append((old_meta["user_id"], old_sid))
            _ACTIVE_SESSIONS[session_id] = {
                "user_id": user_id,
                "last_active": now,
                "turns": 1,
            }

    for del_uid, del_sid in to_delete:
        with contextlib.suppress(Exception):
            await session_service.delete_session(
                app_name=app_name, user_id=del_uid, session_id=del_sid
            )


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    from app.agent import app as adk_app

    session_service = services.get_session_service()
    runner = Runner(
        app=adk_app,
        session_service=session_service,
        artifact_service=services.get_artifact_service(),
        memory_service=services.get_memory_service(),
        auto_create_session=True,
    )
    app.state.runner = runner
    app.state.session_service = session_service
    app.state.agent_app_name = adk_app.name
    logger.info(
        "SafeStageWX unified server started (Vertex AI=%s, model=%s)",
        os.environ.get("GOOGLE_GENAI_USE_VERTEXAI"),
        os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
    )
    try:
        yield
    finally:
        await close_http_client()


_enable_docs = os.environ.get("ENABLE_DOCS", "").lower() == "true"

app = FastAPI(
    title="SafeStageWX",
    description="Event Weather & Climate Safeguard Platform and Gemini Safety Assistant",
    docs_url="/docs" if _enable_docs else None,
    redoc_url="/redoc" if _enable_docs else None,
    openapi_url="/openapi.json" if _enable_docs else None,
    lifespan=lifespan,
)

@app.middleware("http")
async def _body_size_and_security_headers(request: Request, call_next):
    if request.method == "POST":
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_POST_BODY_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content={"status": "error", "reason": "Request body too large."},
                    )
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content={"status": "error", "reason": "Invalid Content-Length header."},
                )
        body = await request.body()
        if len(body) > MAX_POST_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={"status": "error", "reason": "Request body too large."},
            )

    response = await call_next(request)
    path = request.url.path
    if path.startswith("/api/") or path in ("/chat", "/health", "/feedback"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    else:
        response.headers.setdefault("Cache-Control", "public, max-age=300")

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    )
    response.headers["Content-Security-Policy"] = CSP_HEADER
    return response


allow_origins = [
    o.strip().rstrip("/")
    for o in os.getenv("ALLOW_ORIGINS", "https://felix1028.github.io").split(",")
    if o.strip().rstrip("/")
]
if allow_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )


@app.exception_handler(Exception)
async def _json_errors(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s", request.url.path)
    if request.url.path == "/chat":
        return JSONResponse(
            status_code=500,
            content={
                "parts": [
                    {
                        "kind": "text",
                        "text": "The AI assistant is temporarily unavailable. Please try again shortly.",
                    }
                ]
            },
        )
    return JSONResponse(
        status_code=500,
        content={"status": "error", "reason": "Internal server error. Please try again shortly."},
    )


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "ai_configured": _has_llm_credentials(),
        "model": os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
    }


@app.post("/feedback")
def collect_feedback(request: Request, feedback: Feedback) -> Any:
    """Collect and log user feedback to stdout (zero cloud logging cost)."""
    if limited := _check_api_rate_limit(request):
        return limited
    safe_payload = {
        k: _sanitize_log_value(v) for k, v in feedback.model_dump().items()
    }
    logger.info("Feedback received: %s", safe_payload)
    return {"status": "success"}


def _sanitize_context_field(value: str | None) -> str:
    """Strips tag delimiters and control/newline characters from event context strings."""
    if not value:
        return ""
    cleaned = value.replace("<", "").replace(">", "")
    return " ".join(cleaned.split()).strip()


def _format_event_context(ctx: EventContext | None) -> str:
    """Formats validated UI event metadata into a compact, safe context block for the agent."""
    if ctx is None:
        return ""
    lines: list[str] = []
    title = _sanitize_context_field(ctx.title)
    address = _sanitize_context_field(ctx.address)
    event_date = _sanitize_context_field(ctx.date)
    event_time = _sanitize_context_field(ctx.time)
    structure_type = _sanitize_context_field(ctx.structure_type)

    if title:
        lines.append(f"Event Name: {title}")
    if address:
        lines.append(f"Venue / Address: {address}")
    if ctx.lat is not None and ctx.lon is not None:
        lines.append(f"Coordinates: lat={ctx.lat:.5f}, lon={ctx.lon:.5f}")
    if event_date:
        today = datetime.date.today()
        horizon_note = ""
        try:
            delta = (datetime.date.fromisoformat(event_date) - today).days
            if delta == 0:
                horizon_note = " (Today — use live NWS alerts & SPC MDs)"
            elif 1 <= delta <= 7:
                horizon_note = f" ({delta} day(s) away — 7-day NWS forecast window)"
            elif delta > 7:
                horizon_note = f" ({delta} days away — >7 days, use climatology & ENSO)"
            else:
                horizon_note = f" ({abs(delta)} day(s) ago)"
        except ValueError:
            pass
        lines.append(f"Event Date: {event_date}{horizon_note} | Today: {today.isoformat()}")
    if event_time:
        lines.append(f"Start Time: {event_time}")
    if ctx.guests is not None and ctx.guests > 0:
        lines.append(f"Expected Attendees: {ctx.guests}")
    if ctx.warning_radius_miles is not None:
        lines.append(f"Warning Radius Buffer: {ctx.warning_radius_miles} miles")
    if structure_type:
        lines.append(f"Structure Type: {structure_type}")

    if not lines:
        return ""
    return (
        "<configured_event_context>\n"
        + "\n".join(lines)
        + "\n</configured_event_context>\n\n"
    )


@app.post("/chat")
async def chat(req: Request, payload: ChatRequest):
    message = payload.message
    user_id = payload.user_id

    if not _has_llm_credentials():
        return JSONResponse(
            {
                "parts": [
                    {
                        "kind": "text",
                        "text": (
                            "⚠️ **AI Assistant Setup Needed:** Add your free Google AI Studio "
                            "`GEMINI_API_KEY` environment variable (e.g., in Render Dashboard → Environment) "
                            "to enable the AI Safety Assistant. All live NWS alerts, radar, climatology, "
                            "and evacuation tools continue to work without a key."
                        ),
                    }
                ]
            }
        )

    ip = _client_ip(req)
    allowed, retry_after, scope = _check_chat_rate_limit(ip)
    if not allowed:
        minutes = max(1, (retry_after + 59) // 60)
        if scope == "global":
            msg = (
                "⏳ Daily AI assistant quota has been reached to keep SafeStageWX free for everyone. "
                f"Live NWS alerts, radar, and climatology remain available. Please try again in ~{minutes} min."
            )
        else:
            msg = (
                f"⏳ Rate limit reached ({CHAT_RATE_LIMIT_PER_HOUR} AI messages/hour) "
                f"to keep SafeStageWX free for everyone. Please try again in ~{minutes} min."
            )
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={"parts": [{"kind": "text", "text": msg}]},
        )

    runner: Runner = req.app.state.runner
    session_service = req.app.state.session_service
    app_name: str = req.app.state.agent_app_name
    session_id = f"web-session-{user_id}"

    await _prepare_user_session(session_service, app_name, user_id, session_id)

    event_ctx_block = _format_event_context(payload.event_context)
    agent_input_text = f"{event_ctx_block}{message}" if event_ctx_block else message
    content = types.Content(role="user", parts=[types.Part.from_text(text=agent_input_text)])
    final_texts: list[str] = []
    fallback_texts: list[str] = []

    try:
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=content,
        ):
            if not getattr(event, "content", None) or not getattr(event.content, "parts", None):
                continue
            event_texts = []
            for p in event.content.parts:
                text = getattr(p, "text", None)
                if text and not getattr(p, "thought", False):
                    clean = re.sub(r"</?(?:a2a_datapart_json|a2ui-json)>", "", text).strip()
                    if clean:
                        event_texts.append(clean)
            if not event_texts:
                continue
            if event.is_final_response():
                final_texts.extend(event_texts)
            else:
                fallback_texts = event_texts
    except Exception:
        logger.exception("Agent execution failed")
        return JSONResponse(
            status_code=503,
            content={
                "parts": [
                    {
                        "kind": "text",
                        "text": "The AI assistant is temporarily unavailable. Please try again in a moment.",
                    }
                ]
            },
        )

    chosen = final_texts or fallback_texts
    if not chosen:
        chosen = ["(The agent didn't return a reply. Please try rephrasing your question.)"]

    return JSONResponse({"parts": [{"kind": "text", "text": t} for t in chosen]})


@app.get("/api/geocode")
async def geocode(
    request: Request,
    q: str = Query(..., min_length=2, max_length=150),
):
    """Cached server-side geocoder: Nominatim (1 req/s throttled) with Open-Meteo fallback."""
    if limited := _check_api_rate_limit(request):
        return limited

    normalized = q.strip()
    if len(normalized) < 2:
        return JSONResponse(
            status_code=422,
            content={"status": "error", "reason": "Query must be at least 2 characters."},
        )

    cache_key = normalized.lower()
    if cached := _geocode_cache_get(cache_key):
        return JSONResponse(cached)

    global _LAST_NOMINATIM_TS
    client = get_http_client()
    upstream_responded = False

    # 1. Try Nominatim first for street-level addresses (strictly <= 1 req/s).
    try:
        async with _NOMINATIM_LOCK:
            elapsed = time.monotonic() - _LAST_NOMINATIM_TS
            if elapsed < 1.0:
                await asyncio.sleep(1.0 - elapsed)
            _LAST_NOMINATIM_TS = time.monotonic()
            nom_res = await client.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "format": "json",
                    "addressdetails": "1",
                    "limit": "1",
                    "q": normalized,
                },
                headers={"User-Agent": USER_AGENT},
                timeout=8.0,
            )
        if nom_res.status_code == 200:
            upstream_responded = True
            items = nom_res.json()
            if isinstance(items, list) and items:
                item = items[0]
                addr = item.get("address") or {}
                cc = str(addr.get("country_code") or "").upper()
                country = str(addr.get("country") or "")
                result = {
                    "found": True,
                    "is_us": cc in US_COUNTRY_CODES,
                    "lat": float(item["lat"]),
                    "lon": float(item["lon"]),
                    "display_name": str(item.get("display_name") or normalized),
                    "country_code": cc,
                    "country": country,
                }
                _geocode_cache_set(cache_key, result)
                return JSONResponse(result)
    except Exception:
        logger.warning("Nominatim geocoding failed; falling back to Open-Meteo", exc_info=True)

    # 2. Fallback to Open-Meteo Geocoding API.
    try:
        om_res = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": normalized, "count": 1},
            headers={"User-Agent": USER_AGENT},
            timeout=6.0,
        )
        if om_res.status_code == 200:
            upstream_responded = True
            results = om_res.json().get("results") or []
            if results:
                item = results[0]
                cc = str(item.get("country_code") or "").upper()
                country = str(item.get("country") or "")
                display = ", ".join(
                    p for p in (item.get("name"), item.get("admin1"), country) if p
                )
                result = {
                    "found": True,
                    "is_us": cc in US_COUNTRY_CODES,
                    "lat": float(item["latitude"]),
                    "lon": float(item["longitude"]),
                    "display_name": display or normalized,
                    "country_code": cc,
                    "country": country,
                }
                _geocode_cache_set(cache_key, result)
                return JSONResponse(result)
    except Exception:
        logger.warning("Open-Meteo geocoding failed", exc_info=True)

    not_found = {
        "found": False,
        "is_us": False,
        "lat": None,
        "lon": None,
        "display_name": "",
        "country_code": "",
        "country": "",
    }
    if upstream_responded:
        _geocode_cache_set(cache_key, not_found)
    return JSONResponse(not_found)


@app.get("/api/afd")
async def get_afd(
    request: Request,
    lat: float = Query(32.0008, ge=-90.0, le=90.0, allow_inf_nan=False),
    lon: float = Query(-80.9735, ge=-180.0, le=180.0, allow_inf_nan=False),
):
    """Fetches real-time NWS Area Forecast Discussion (AFD) for the local WFO."""
    if limited := _check_api_rate_limit(request):
        return limited

    cache_key = ("afd", round(lat, 2), round(lon, 2))
    if cached := _cache_get(cache_key):
        return JSONResponse(cached)

    client = get_http_client()
    try:
        pts_status, props = await fetch_nws_points(lat, lon, client=client)
        if pts_status != 200 or not props:
            return JSONResponse({
                "has_briefing": False,
                "reason": "Unable to retrieve local NWS forecast office for coordinates.",
            })

        cwa = props.get("cwa")
        office_url = props.get("forecastOffice")
        if not is_valid_cwa(cwa):
            return JSONResponse({
                "has_briefing": False,
                "reason": "No valid local CWA office found for coordinates.",
            })

        web_url = f"https://forecast.weather.gov/product.php?site={cwa}&product=AFD&issuedby={cwa}"
        afd_res = await client.get(
            f"https://api.weather.gov/products/types/AFD/locations/{cwa}",
            headers={"User-Agent": USER_AGENT},
            timeout=10.0,
        )
        if afd_res.status_code != 200:
            return JSONResponse({
                "has_briefing": False,
                "cwa": cwa,
                "reason": "No discussion product found for local office.",
            })

        graph = afd_res.json().get("@graph", [])
        if not graph:
            return JSONResponse({
                "has_briefing": False,
                "cwa": cwa,
                "reason": "No active discussion products available.",
            })

        latest_id = graph[0].get("id")
        if not is_valid_product_id(latest_id):
            return JSONResponse({
                "has_briefing": False,
                "cwa": cwa,
                "reason": "Invalid discussion product identifier.",
            })

        prod_res = await client.get(
            f"https://api.weather.gov/products/{latest_id}",
            headers={"User-Agent": USER_AGENT},
            timeout=10.0,
        )
        if prod_res.status_code != 200:
            return JSONResponse({
                "has_briefing": False,
                "cwa": cwa,
                "reason": "Failed to load local discussion product.",
            })

        prod_data = prod_res.json()
        raw_text = prod_data.get("productText", "")
        if not raw_text or not raw_text.strip():
            return JSONResponse({
                "has_briefing": False,
                "cwa": cwa,
                "reason": "Empty discussion product text.",
            })

        payload = {
            "has_briefing": True,
            "cwa": cwa,
            "forecast_office": office_url,
            "web_url": web_url,
            "issuance_time": prod_data.get("issuanceTime"),
            "product_text": raw_text,
            "plain_english_summary": summarize_afd_plain_english(raw_text),
        }
        _cache_set(cache_key, payload)
        return JSONResponse(payload)
    except Exception:
        logger.exception("Error fetching /api/afd")
        return JSONResponse({
            "has_briefing": False,
            "reason": "Temporary weather service error. Please try again.",
        })


@app.get("/api/hwo")
async def get_hwo(
    request: Request,
    lat: float = Query(32.0008, ge=-90.0, le=90.0, allow_inf_nan=False),
    lon: float = Query(-80.9735, ge=-180.0, le=180.0, allow_inf_nan=False),
):
    """Fetches real-time NWS Hazardous Weather Outlook (HWO) for the local WFO."""
    if limited := _check_api_rate_limit(request):
        return limited

    cache_key = ("hwo", round(lat, 2), round(lon, 2))
    if cached := _cache_get(cache_key):
        return JSONResponse(cached)

    client = get_http_client()
    try:
        pts_status, props = await fetch_nws_points(lat, lon, client=client)
        if pts_status != 200 or not props:
            return JSONResponse({
                "has_hwo": False,
                "reason": "Unable to retrieve local NWS forecast office for coordinates.",
            })

        cwa = props.get("cwa")
        office_url = props.get("forecastOffice")
        if not is_valid_cwa(cwa):
            return JSONResponse({
                "has_hwo": False,
                "reason": "No valid local CWA office found for coordinates.",
            })

        web_url = f"https://forecast.weather.gov/product.php?site={cwa}&product=HWO&issuedby={cwa}"
        hwo_res = await client.get(
            f"https://api.weather.gov/products/types/HWO/locations/{cwa}",
            headers={"User-Agent": USER_AGENT},
            timeout=10.0,
        )
        if hwo_res.status_code != 200:
            return JSONResponse({
                "has_hwo": False,
                "cwa": cwa,
                "reason": "No HWO product endpoint found for local office.",
            })

        graph = hwo_res.json().get("@graph", [])
        if not graph:
            return JSONResponse({
                "has_hwo": False,
                "cwa": cwa,
                "reason": "No active Hazardous Weather Outlooks found.",
            })

        latest_id = graph[0].get("id")
        if not is_valid_product_id(latest_id):
            return JSONResponse({
                "has_hwo": False,
                "cwa": cwa,
                "reason": "Invalid HWO product identifier.",
            })

        prod_res = await client.get(
            f"https://api.weather.gov/products/{latest_id}",
            headers={"User-Agent": USER_AGENT},
            timeout=10.0,
        )
        if prod_res.status_code != 200:
            return JSONResponse({
                "has_hwo": False,
                "cwa": cwa,
                "reason": "Failed to load local HWO product details.",
            })

        prod_data = prod_res.json()
        raw_text = prod_data.get("productText", "")
        if not raw_text or not raw_text.strip():
            return JSONResponse({
                "has_hwo": False,
                "cwa": cwa,
                "reason": "Empty HWO product text.",
            })

        payload = {
            "has_hwo": True,
            "cwa": cwa,
            "forecast_office": office_url,
            "web_url": web_url,
            "issuance_time": prod_data.get("issuanceTime"),
            "product_text": raw_text,
            "plain_english_summary": summarize_hwo_plain_english(raw_text),
        }
        _cache_set(cache_key, payload)
        return JSONResponse(payload)
    except Exception:
        logger.exception("Error fetching /api/hwo")
        return JSONResponse({
            "has_hwo": False,
            "reason": "Temporary weather service error. Please try again.",
        })


@app.get("/api/climatology")
async def get_climatology(
    request: Request,
    lat: float = Query(32.0008, ge=-90.0, le=90.0, allow_inf_nan=False),
    lon: float = Query(-80.9735, ge=-180.0, le=180.0, allow_inf_nan=False),
    target_date: str = Query("2026-08-13", pattern=r"^\d{4}-\d{2}-\d{2}$"),
    location: str = Query("", max_length=120),
    attendees: int = Query(100, ge=1, le=500000),
    structure: str = Query("Open Air", max_length=60),
):
    """Fetches long-term climatology, annual temperature curve, ENSO teleconnections, and safeguards."""
    if limited := _check_api_rate_limit(request):
        return limited

    try:
        report = await get_climatology_full_report(
            lat=lat,
            lon=lon,
            target_date_str=target_date,
            location_name=location,
            structure_type=structure,
            attendee_count=attendees,
        )
        return JSONResponse({"status": "success", "data": report})
    except Exception:
        logger.exception("Error computing /api/climatology")
        return JSONResponse(
            {"status": "error", "reason": "Temporary climatology service error. Please try again."},
            status_code=500,
        )


@app.get("/api/current-threat")
async def get_current_threat(
    request: Request,
    lat: float = Query(32.0008, ge=-90.0, le=90.0, allow_inf_nan=False),
    lon: float = Query(-80.9735, ge=-180.0, le=180.0, allow_inf_nan=False),
    event_date: str = Query("", max_length=20),
):
    """Synthesizes real-time NWS active alerts and point forecast to highlight today's primary threat."""
    if limited := _check_api_rate_limit(request):
        return limited

    del event_date  # Accepted for query compatibility; not part of cache key.
    cache_key = ("current_threat", round(lat, 2), round(lon, 2))
    if cached := _cache_get(cache_key):
        return JSONResponse(cached)

    client = get_http_client()
    features: list[dict[str, Any]] = []
    alerts_ok = False
    try:
        al_res = await client.get(
            f"https://api.weather.gov/alerts/active?point={lat:.4f},{lon:.4f}",
            headers={"User-Agent": USER_AGENT},
            timeout=8.0,
        )
        if al_res.status_code == 200:
            features = al_res.json().get("features", [])
            alerts_ok = True
    except Exception:
        logger.warning("Failed to fetch NWS active alerts for /api/current-threat", exc_info=True)

    forecast_period: dict[str, Any] | None = None
    forecast_ok = False
    cwa = "N/A"
    is_outside_us = False

    try:
        pts_status, props = await fetch_nws_points(lat, lon, client=client)
        if pts_status == 404:
            is_outside_us = True
        elif pts_status == 200 and props:
            raw_cwa = props.get("cwa")
            if is_valid_cwa(raw_cwa):
                cwa = raw_cwa
            fc_url = props.get("forecast")
            if is_valid_nws_url(fc_url):
                fc_res = await client.get(
                    fc_url, headers={"User-Agent": USER_AGENT}, timeout=8.0
                )
                if fc_res.status_code == 200:
                    periods = fc_res.json().get("properties", {}).get("periods", [])
                    if periods:
                        forecast_period = periods[0]
                        forecast_ok = True
    except Exception:
        logger.warning("Failed to fetch NWS forecast for /api/current-threat", exc_info=True)

    if is_outside_us:
        payload = {
            "status": "outside_domain",
            "is_today": True,
            "severity": "MONITORING",
            "icon": "location_off",
            "headline": "Venue Outside National Weather Service (NWS) Coverage",
            "description": (
                "The selected venue coordinates fall outside the United States National Weather Service "
                "forecast domain. SafeStageWX monitors outdoor events within the 50 U.S. states and U.S. territories."
            ),
            "action": "Please configure a venue located within the United States or U.S. territories.",
            "active_alerts": [],
            "short_forecast": "Outside NWS Domain",
            "temperature": "--",
            "wind": "--",
            "cwa": "N/A",
        }
        _cache_set(cache_key, payload)
        return JSONResponse(payload)

    # Never fabricate clear weather when NWS alerts AND forecast both fail; never cache failures.
    if not alerts_ok and not forecast_ok:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "is_today": True,
                "severity": "UNAVAILABLE",
                "icon": "cloud_off",
                "headline": "NWS Data Temporarily Unavailable",
                "description": (
                    "Unable to reach National Weather Service APIs right now. "
                    "Check weather.gov directly for active warnings."
                ),
                "action": "Verify live alerts directly at weather.gov before making crowd safety decisions.",
                "active_alerts": [],
                "short_forecast": "Unavailable",
                "temperature": "--",
                "wind": "--",
                "cwa": "N/A",
            },
        )

    active_events = [
        f.get("properties", {}).get("event", "")
        for f in features
        if f.get("properties", {}).get("event")
    ]
    short_fc = forecast_period.get("shortForecast", "") if forecast_period else ""
    detailed_fc = forecast_period.get("detailedForecast", "") if forecast_period else ""
    if forecast_period and forecast_period.get("temperature") is not None:
        temp = f"{forecast_period.get('temperature')}°{forecast_period.get('temperatureUnit', 'F')}"
    else:
        temp = "--"
    wind = forecast_period.get("windSpeed", "--") if forecast_period else "--"

    is_warning = any("Warning" in e for e in active_events)
    is_watch = any("Watch" in e for e in active_events)
    is_advisory = any("Advisory" in e or "Statement" in e for e in active_events)

    has_convective = any(
        k in short_fc.lower() or k in detailed_fc.lower()
        for k in ["thunderstorm", "storm", "lightning", "showers"]
    )
    has_heat = any(
        k in short_fc.lower() or k in detailed_fc.lower()
        for k in ["heat", "100", "105", "110"]
    )
    has_wind = any(
        k in short_fc.lower() or k in detailed_fc.lower()
        for k in ["wind", "gust", "breezy", "gale"]
    )

    if is_warning:
        severity = "CRITICAL"
        icon = "warning"
        headline = f"Active NWS Warning: {active_events[0]}"
        desc = f"Official NWS {active_events[0]} directly affecting venue coordinates. {detailed_fc}".strip()
        action = "Activate Emergency Action Plan immediately. Direct all attendees to permanent sturdy indoor shelter and halt outdoor performances."
    elif is_watch:
        severity = "HIGH"
        icon = "thunderstorm"
        headline = f"Active NWS Watch: {active_events[0]}"
        desc = f"A {active_events[0]} is active for the venue area. Atmosphere is favorable for severe weather development. {detailed_fc}".strip()
        action = "Brief stage management, stagehands, and security. Stand by for immediate shelter broadcast if warning polygons trigger."
    elif has_convective:
        severity = "ELEVATED"
        icon = "bolt"
        headline = f"{short_fc} Expected Today"
        advisory_suffix = f" (Active NWS Advisory: {active_events[0]})" if is_advisory else ""
        desc = f"{detailed_fc}{advisory_suffix}"
        action = "Enforce 20-mile lightning shelter trigger (18-min lead time). Maintain continuous live Doppler radar monitoring and secure tent ballasts."
    elif is_advisory:
        severity = "ELEVATED"
        icon = "campaign"
        headline = f"Active NWS Advisory: {active_events[0]}"
        desc = f"NWS {active_events[0]} active for venue region. {detailed_fc}".strip()
        action = "Review venue safety checklists. Monitor live Doppler radar and coastal weather updates."
    elif has_heat:
        severity = "ELEVATED"
        icon = "thermostat"
        headline = f"High Heat Index & Sun Exposure (High {temp})"
        desc = f"{detailed_fc}"
        action = "Provide free hydration refill stations, deploy misting fans, and stage EMS cooling cots for heat exhaustion mitigation."
    elif has_wind:
        severity = "ELEVATED"
        icon = "air"
        headline = f"Elevated Wind Conditions ({wind})"
        desc = f"{detailed_fc}"
        action = "Monitor stage anemometer continuously. Prepare to lower video walls at 30 mph and enforce 35 mph stage canopy cutoff."
    else:
        severity = "MONITORING"
        icon = "check_circle"
        headline = (
            f"{short_fc} (High {temp})"
            if short_fc
            else "No Active NWS Warnings (Point Forecast Unavailable)"
            if not forecast_ok
            else f"Clear Conditions (High {temp})"
        )
        desc = (
            detailed_fc
            or "No active NWS warnings or advisories reported at this time."
        )
        action = "Maintain standard weather monitoring throughout event hours."

    payload = {
        "status": "success",
        "is_today": True,
        "severity": severity,
        "icon": icon,
        "headline": headline,
        "description": desc,
        "action": action,
        "active_alerts": active_events,
        "short_forecast": short_fc or ("Unavailable" if not forecast_ok else ""),
        "temperature": temp,
        "wind": wind,
        "cwa": cwa,
    }
    if alerts_ok and forecast_ok:
        _cache_set(cache_key, payload)
    return JSONResponse(payload)


# Serve the SafeStageWX UI (mounted last so /api/*, /chat, /health win).
if os.path.isdir(STATIC_DIR):
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
