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

"""SafeStageWX Long-Term Climatology & Seasonal Hazard Engine.

Provides multi-year empirical weather distributions, percentiles (P10, Median, P90),
full-year annual temperature positioning, NOAA CPC ENSO (El Niño / La Niña) teleconnection
analysis, and actionable site preparedness recommendations for outdoor events.
"""

from __future__ import annotations

import asyncio
import collections
import datetime
import logging
import math
import re
import time
from typing import Any

import httpx

logger = logging.getLogger("safestagewx.climatology")

USER_AGENT = "SafeStageWX/1.0 (+https://github.com/felix1028/buildwithgemini-safestagewx)"

# Shared lazy httpx.AsyncClient (closed on FastAPI lifespan shutdown).
_HTTP_CLIENT: httpx.AsyncClient | None = None
_HTTP_CLIENT_LOOP: asyncio.AbstractEventLoop | None = None

# Bounded LRU cache for 15-year Open-Meteo archive series, keyed by (round(lat, 2), round(lon, 2)).
ARCHIVE_CACHE_MAX = 64
ARCHIVE_CACHE_TTL_SECONDS = 86400
_ARCHIVE_CACHE: collections.OrderedDict[
    tuple[float, float], tuple[float, dict[str, Any]]
] = collections.OrderedDict()

# In-memory cache for NOAA CPC ENSO status (24h TTL; never caches failed fetches).
ENSO_CACHE_TTL_SECONDS = 86400
_ENSO_CACHE: dict[str, Any] = {}

_MONTH_ABBR = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]
_MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def get_http_client() -> httpx.AsyncClient:
    """Returns a shared async HTTP client with compliant User-Agent and connection pooling."""
    global _HTTP_CLIENT, _HTTP_CLIENT_LOOP
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if (
        _HTTP_CLIENT is None
        or _HTTP_CLIENT.is_closed
        or (current_loop is not None and _HTTP_CLIENT_LOOP is not current_loop)
    ):
        _HTTP_CLIENT = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx.Timeout(15.0, connect=5.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
        _HTTP_CLIENT_LOOP = current_loop
    return _HTTP_CLIENT


async def close_http_client() -> None:
    """Closes the shared async HTTP client on server shutdown."""
    global _HTTP_CLIENT, _HTTP_CLIENT_LOOP
    client = _HTTP_CLIENT
    _HTTP_CLIENT = None
    _HTTP_CLIENT_LOOP = None
    if client is not None and not client.is_closed:
        await client.aclose()


def _archive_cache_get(key: tuple[float, float]) -> dict[str, Any] | None:
    entry = _ARCHIVE_CACHE.get(key)
    if entry is None:
        return None
    cached_at, data = entry
    if (time.monotonic() - cached_at) >= ARCHIVE_CACHE_TTL_SECONDS:
        _ARCHIVE_CACHE.pop(key, None)
        return None
    _ARCHIVE_CACHE.move_to_end(key)
    return data


def _archive_cache_set(key: tuple[float, float], data: dict[str, Any]) -> None:
    now = time.monotonic()
    expired = [
        k for k, (ts, _) in _ARCHIVE_CACHE.items()
        if (now - ts) >= ARCHIVE_CACHE_TTL_SECONDS
    ]
    for k in expired:
        _ARCHIVE_CACHE.pop(k, None)
    while len(_ARCHIVE_CACHE) >= ARCHIVE_CACHE_MAX and key not in _ARCHIVE_CACHE:
        _ARCHIVE_CACHE.popitem(last=False)
    _ARCHIVE_CACHE[key] = (now, data)
    _ARCHIVE_CACHE.move_to_end(key)


def calculate_percentile(data: list[float], percentile: float) -> float:
    """Calculates percentile (0-100) using linear interpolation."""
    if not data:
        return 0.0
    sorted_d = sorted(data)
    n = len(sorted_d)
    if n == 1:
        return float(sorted_d[0])

    k = (n - 1) * (percentile / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(sorted_d[int(k)])
    d0 = sorted_d[int(f)] * (c - k)
    d1 = sorted_d[int(c)] * (k - f)
    return round(d0 + d1, 1)


def determine_us_region(lat: float, lon: float) -> str:
    """Classifies lat/long coordinates into standard US climatic teleconnection regions."""
    if 24.0 <= lat <= 35.0 and -88.0 <= lon <= -75.0:
        return "Southeast"
    elif 25.0 <= lat <= 32.0 and -98.0 <= lon <= -88.0:
        return "Gulf Coast"
    elif 35.0 < lat <= 41.0 and -82.0 <= lon <= -73.0:
        return "Mid-Atlantic"
    elif 41.0 < lat <= 48.0 and -79.0 <= lon <= -67.0:
        return "Northeast"
    elif 37.0 <= lat <= 49.0 and -92.0 <= lon <= -80.0:
        return "Midwest / Ohio Valley"
    elif 40.0 <= lat <= 49.0 and -104.0 <= lon <= -92.0:
        return "Northern Plains"
    elif 31.0 <= lat <= 40.0 and -104.0 <= lon <= -94.0:
        return "Southern Plains"
    elif 31.0 <= lat <= 42.0 and -115.0 <= lon <= -104.0:
        return "Southwest"
    elif 32.5 <= lat <= 42.0 and -125.0 <= lon <= -114.0:
        return "California"
    elif 42.0 < lat <= 49.0 and -125.0 <= lon <= -111.0:
        return "Pacific Northwest"
    else:
        if lon < -105.0:
            return "Western US"
        elif lon < -90.0:
            return "Central US"
        else:
            return "Eastern US"


async def fetch_noaa_enso_status() -> dict[str, Any]:
    """Fetches real-time ENSO (El Niño / La Niña) status from NOAA CPC feeds.

    Never caches failed fetches so transient outages recover on the next call.
    """
    global _ENSO_CACHE
    now = time.monotonic()
    if _ENSO_CACHE and (now - _ENSO_CACHE.get("cached_at", 0.0)) < ENSO_CACHE_TTL_SECONDS:
        return _ENSO_CACHE["data"]

    headers = {"User-Agent": USER_AGENT}
    phase = "ENSO-Neutral"
    oni_value = 0.0
    advisory_headline = "ENSO-Neutral Conditions Present"
    summary_text = (
        "Equatorial sea surface temperatures are near average across most of the Pacific Ocean."
    )

    oni_ok = False
    adv_ok = False
    client = get_http_client()

    try:
        oni_res = await client.get(
            "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt",
            headers=headers,
            timeout=8.0,
        )
        if oni_res.status_code == 200:
            lines = [line.strip() for line in oni_res.text.strip().split("\n") if line.strip()]
            if lines:
                last_line = lines[-1].split()
                if len(last_line) >= 4:
                    try:
                        oni_value = float(last_line[-1])
                        oni_ok = True
                    except ValueError:
                        pass
    except Exception:
        logger.warning("Failed to fetch NOAA CPC ONI index", exc_info=True)

    try:
        adv_res = await client.get(
            "https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso_advisory/ensodisc.shtml",
            headers=headers,
            timeout=8.0,
        )
        if adv_res.status_code == 200:
            adv_ok = True
            match = re.search(
                r"ENSO Alert System Status:\s*</font>[\s\S]*?<span[^>]*>([^<]+)</span>",
                adv_res.text,
                re.IGNORECASE,
            )
            if match:
                advisory_headline = match.group(1).strip()
    except Exception:
        logger.warning("Failed to fetch NOAA CPC ENSO advisory", exc_info=True)

    adv_lower = advisory_headline.lower()
    if "el niño" in adv_lower or "el nino" in adv_lower:
        phase = "El Niño Watch" if "watch" in adv_lower else "El Niño Advisory (Active El Niño)"
    elif "la niña" in adv_lower or "la nina" in adv_lower:
        phase = "La Niña Watch" if "watch" in adv_lower else "La Niña Advisory (Active La Niña)"
    elif oni_value >= 0.5:
        phase = "El Niño Conditions (Warm Phase)"
    elif oni_value <= -0.5:
        phase = "La Niña Conditions (Cool Phase)"
    else:
        phase = "ENSO-Neutral"

    succeeded = oni_ok or adv_ok
    enso_info = {
        "phase": phase,
        "advisory_headline": (
            advisory_headline if succeeded else "ENSO Status Temporarily Unavailable (Baseline Assumed)"
        ),
        "oni_value": oni_value,
        "summary": summary_text,
        "source": "NOAA Climate Prediction Center (CPC)",
        "data_source": "noaa-cpc" if succeeded else "fallback",
    }

    if succeeded:
        _ENSO_CACHE = {"cached_at": now, "data": enso_info}
    return enso_info


def get_regional_enso_teleconnection(
    region: str, month: int, enso_phase: str
) -> dict[str, Any]:
    """Evaluates regional and seasonal teleconnection impacts of ENSO on outdoor events."""
    is_el_nino = "el niño" in enso_phase.lower() or "el nino" in enso_phase.lower()
    is_la_nina = "la niña" in enso_phase.lower() or "la nina" in enso_phase.lower()

    season = (
        "Winter"
        if month in [12, 1, 2]
        else "Spring"
        if month in [3, 4, 5]
        else "Summer"
        if month in [6, 7, 8]
        else "Fall"
    )

    impact: dict[str, Any] = {
        "region": region,
        "month": month,
        "season": season,
        "enso_phase": enso_phase,
        "temperature_anomaly": "Near Climatological Normal",
        "precipitation_anomaly": "Near Climatological Normal",
        "tropical_impact": "None / Normal baseline",
        "crowd_safety_risk": "Standard seasonal monitoring.",
        "operational_action": "Follow standard event operations and structural wind limits.",
    }

    if is_la_nina:
        if region in ["Southeast", "Gulf Coast", "Mid-Atlantic", "Eastern US"] and month in [
            6, 7, 8, 9, 10, 11
        ]:
            impact["tropical_impact"] = (
                "⚠️ Heightened Atlantic Tropical Cyclone & Hurricane Activity: "
                "La Niña suppresses vertical wind shear across the Atlantic basin and Caribbean, "
                "significantly increasing the likelihood of tropical storms, squalls, and major hurricanes."
            )
            impact["operational_action"] = (
                "Establish a strict 72-hour and 48-hour tropical storm trigger matrix. "
                "Ensure stage ballast, roof scrims, and temporary structures can be dropped and secured rapidly."
            )

        if region in ["Southeast", "Gulf Coast"]:
            if season in ["Winter", "Spring"]:
                impact["temperature_anomaly"] = "Leans +1.5°F to +3°F warmer than normal."
                impact["precipitation_anomaly"] = (
                    "Leans drier than normal; elevated drought and flash fire risk."
                )
                impact["crowd_safety_risk"] = (
                    "Increased heat stress frequency during warm winter/spring spells."
                )
            else:
                impact["temperature_anomaly"] = (
                    "Leans hotter than normal with elevated heat index values."
                )
                impact["precipitation_anomaly"] = (
                    "Variable convective rain; elevated tropical moisture risk."
                )
        elif region in ["Midwest / Ohio Valley", "Northeast"]:
            if season in ["Winter", "Spring"]:
                impact["temperature_anomaly"] = (
                    "Variable; frequent cold air outbreaks and polar jet incursions."
                )
                impact["precipitation_anomaly"] = (
                    "Wetter and stormier than normal; elevated snow and ice storm frequency."
                )
                impact["crowd_safety_risk"] = (
                    "Severe ice accumulation on stage trusses and frozen ground hazards."
                )
                impact["operational_action"] = (
                    "Inspect structural snow load ratings (ANSI E1.21) and provide enclosed heated pedestrian shelters."
                )
        elif region in ["Pacific Northwest"]:
            if season in ["Winter", "Spring"]:
                impact["temperature_anomaly"] = "Leans cooler than normal."
                impact["precipitation_anomaly"] = (
                    "Significantly wetter than normal with heavy mountain snowpack."
                )
                impact["crowd_safety_risk"] = (
                    "Heavy ground saturation and high wind event risks."
                )
                impact["operational_action"] = (
                    "Require full interlocking turf flooring and mud sills under temporary structural footings."
                )
        elif region in ["California", "Southwest"]:
            impact["precipitation_anomaly"] = (
                "Below-normal precipitation; persistent dry spells and elevated wildfire smoke risk."
            )
            impact["operational_action"] = (
                "Prepare air quality (AQI) monitoring and dust suppression protocols."
            )

    elif is_el_nino:
        if region in ["Southeast", "Gulf Coast", "Mid-Atlantic", "Eastern US"] and month in [
            6, 7, 8, 9, 10, 11
        ]:
            impact["tropical_impact"] = (
                "🛡️ Reduced Atlantic Tropical Cyclone Activity: "
                "El Niño generates strong vertical wind shear across the Caribbean and tropical Atlantic, "
                "statistically suppressing Atlantic hurricane formation and intensification."
            )

        if region in ["Southeast", "Gulf Coast"]:
            if season in ["Winter", "Spring"]:
                impact["temperature_anomaly"] = (
                    "Leans -1.0°F to -2.5°F cooler than normal due to persistent cloud cover."
                )
                impact["precipitation_anomaly"] = (
                    "Significantly wetter than normal (+25% to +50% precipitation anomaly)."
                )
                impact["crowd_safety_risk"] = (
                    "Heightened subtropical jet activity brings repeated severe convective storms, squall lines, and flash flooding."
                )
                impact["operational_action"] = (
                    "Heavy-duty ground protection mats required throughout venue. Stage legs require load distribution mud pads."
                )
        elif region in ["California", "Southwest"]:
            if season in ["Winter", "Spring"]:
                impact["precipitation_anomaly"] = (
                    "Elevated frequency of Pacific atmospheric rivers and heavy downpours."
                )
                impact["crowd_safety_risk"] = (
                    "High runoff, mudslides, and sudden torrential rainfall."
                )
                impact["operational_action"] = (
                    "Verify site grading, sump pumps, and perimeter stormwater diversions."
                )
        elif region in ["Midwest / Ohio Valley", "Northern Plains"]:
            if season in ["Winter", "Spring"]:
                impact["temperature_anomaly"] = (
                    "Milder and warmer winter conditions on average; below-normal snowfall."
                )
                impact["precipitation_anomaly"] = "Drier than normal."

    else:
        impact["summary"] = (
            "ENSO-Neutral conditions indicate climatological baseline conditions dominate "
            "without strong tropical Pacific forcing."
        )

    return impact


async def fetch_open_meteo_archive_series(
    lat: float, lon: float, years_back: int = 15
) -> dict[str, Any] | None:
    """Fetches a single 15-year Open-Meteo daily archive series, cached by (round(lat,2), round(lon,2)).

    Never caches failed or empty responses.
    """
    cache_key = (round(lat, 2), round(lon, 2))
    cached = _archive_cache_get(cache_key)
    if cached is not None:
        return cached

    current_year = datetime.datetime.now(datetime.UTC).date().year
    start_year = max(1950, current_year - years_back)
    end_year = current_year - 1

    url = (
        f"https://archive-api.open-meteo.com/v1/archive?"
        f"latitude={lat:.4f}&longitude={lon:.4f}"
        f"&start_date={start_year}-01-01&end_date={end_year}-12-31"
        f"&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,wind_gusts_10m_max"
        f"&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch"
        f"&timezone=auto"
    )

    try:
        client = get_http_client()
        res = await client.get(url, headers={"User-Agent": USER_AGENT}, timeout=15.0)
        if res.status_code != 200:
            logger.warning("Open-Meteo archive returned HTTP %s", res.status_code)
            return None

        daily = res.json().get("daily", {})
        times = daily.get("time", [])
        t_maxs = daily.get("temperature_2m_max", [])
        t_mins = daily.get("temperature_2m_min", [])
        if not times or not t_maxs or not t_mins:
            return None

        series = {
            "time": times,
            "temperature_2m_max": t_maxs,
            "temperature_2m_min": t_mins,
            "precipitation_sum": daily.get("precipitation_sum", []),
            "wind_gusts_10m_max": daily.get("wind_gusts_10m_max", []),
        }
        _archive_cache_set(cache_key, series)
        return series
    except Exception:
        logger.warning("Failed to fetch Open-Meteo archive series", exc_info=True)
        return None


def derive_annual_curve(daily_series: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Derives the 12-month annual temperature ribbon from the 15-year archive series."""
    monthly_curve: list[dict[str, Any]] = []

    if daily_series:
        times = daily_series.get("time", [])
        t_maxs = daily_series.get("temperature_2m_max", [])
        t_mins = daily_series.get("temperature_2m_min", [])

        month_buckets: dict[int, dict[str, list[float]]] = {
            m: {"max": [], "min": []} for m in range(1, 13)
        }
        for i, dt_str in enumerate(times):
            try:
                m = int(dt_str[5:7])
                if i < len(t_maxs) and i < len(t_mins) and t_maxs[i] is not None and t_mins[i] is not None:
                    month_buckets[m]["max"].append(float(t_maxs[i]))
                    month_buckets[m]["min"].append(float(t_mins[i]))
            except Exception:
                continue

        for m in range(1, 13):
            b_max = month_buckets[m]["max"]
            b_min = month_buckets[m]["min"]
            if b_max and b_min:
                monthly_curve.append({
                    "month": m,
                    "name": _MONTH_ABBR[m - 1],
                    "avg_high": round(sum(b_max) / len(b_max), 1),
                    "avg_low": round(sum(b_min) / len(b_min), 1),
                    "p90_high": calculate_percentile(b_max, 90),
                    "p10_low": calculate_percentile(b_min, 10),
                })

    if not monthly_curve:
        base_high = 70.0
        amp = 20.0
        for m in range(1, 13):
            angle = (m - 1 - 6) * (2 * math.pi / 12)
            high = round(base_high + amp * math.cos(angle - math.pi), 1)
            low = round(high - 18.0, 1)
            monthly_curve.append({
                "month": m,
                "name": _MONTH_ABBR[m - 1],
                "avg_high": high,
                "avg_low": low,
                "p90_high": round(high + 5.0, 1),
                "p10_low": round(low - 5.0, 1),
            })

    return monthly_curve


def extract_window_records(
    daily_series: dict[str, Any] | None,
    target_date_str: str,
    window_days: int = 14,
) -> list[dict[str, Any]]:
    """Extracts +/- window_days daily observations around target_date from the cached 15-year series."""
    if not daily_series:
        return []

    try:
        t_date = datetime.date.fromisoformat(target_date_str)
    except Exception:
        t_date = datetime.datetime.now(datetime.UTC).date()

    times = daily_series.get("time", [])
    t_maxs = daily_series.get("temperature_2m_max", [])
    t_mins = daily_series.get("temperature_2m_min", [])
    precips = daily_series.get("precipitation_sum", [])
    gusts = daily_series.get("wind_gusts_10m_max", [])

    t_doy = t_date.timetuple().tm_yday
    records: list[dict[str, Any]] = []

    for i, dt_str in enumerate(times):
        try:
            dt = datetime.date.fromisoformat(dt_str)
        except Exception:
            continue

        doy = dt.timetuple().tm_yday
        diff = abs(doy - t_doy)
        if diff > 182:
            diff = 365 - diff

        if diff <= window_days:
            t_max = t_maxs[i] if i < len(t_maxs) and t_maxs[i] is not None else None
            t_min = t_mins[i] if i < len(t_mins) and t_mins[i] is not None else None
            pr = precips[i] if i < len(precips) and precips[i] is not None else 0.0
            wg = gusts[i] if i < len(gusts) and gusts[i] is not None else None

            if t_max is not None and t_min is not None:
                records.append({
                    "date": dt_str,
                    "year": dt.year,
                    "month": dt.month,
                    "day": dt.day,
                    "t_max": float(t_max),
                    "t_min": float(t_min),
                    "precip": float(pr),
                    "gust": float(wg) if wg is not None else 15.0,
                })

    return records


def generate_histogram_bins(data: list[float], num_bins: int = 8) -> dict[str, Any]:
    """Computes histogram distribution bins for chart rendering."""
    if not data:
        return {"labels": [], "counts": [], "bin_edges": []}

    d_min = math.floor(min(data))
    d_max = math.ceil(max(data))
    if d_min == d_max:
        return {"labels": [f"{d_min}"], "counts": [len(data)], "bin_edges": [d_min, d_max]}

    bin_width = (d_max - d_min) / num_bins
    edges = [round(d_min + i * bin_width, 1) for i in range(num_bins + 1)]
    counts = [0] * num_bins
    labels = [f"{edges[i]}-{edges[i + 1]}" for i in range(num_bins)]

    for val in data:
        idx = min(int((val - d_min) / bin_width), num_bins - 1)
        if idx >= 0:
            counts[idx] += 1

    return {"labels": labels, "counts": counts, "bin_edges": edges}


def evaluate_climatological_hazards(
    metrics: dict[str, Any],
    enso_impact: dict[str, Any],
    structure_type: str = "Open Air",
    attendee_count: int = 100,
) -> list[dict[str, Any]]:
    """Evaluates specific operational hazards (Heat Stroke, Flooring/Mud, Wind on Structures, Freeze)."""
    hazards: list[dict[str, Any]] = []

    high_p90 = metrics["temp_high"]["p90"]
    high_median = metrics["temp_high"]["median"]
    pct_over_90 = metrics["temp_high"]["pct_over_90"]
    pct_over_95 = metrics["temp_high"]["pct_over_95"]

    if high_p90 >= 95.0 or pct_over_95 >= 20.0 or pct_over_90 >= 50.0:
        hazards.append({
            "category": "HEAT",
            "level": "EXTREME" if high_p90 >= 98.0 else "HIGH",
            "title": "Severe Heat Exhaustion & Heat Stroke Hazard",
            "stat_callout": f"90th Percentile High: {high_p90}°F ({pct_over_90}% of days exceed 90°F)",
            "description": (
                f"Historical observations show extreme daytime heat in {metrics['season_window']} "
                f"with 90th percentile temperatures reaching {high_p90}°F. Crowd density and lack of shade "
                "significantly multiply heat stress and cardiac strain."
            ),
            "safeguards": [
                f"Deploy mandatory shaded recovery tents (minimum 1 sq ft shade per 5 attendees = {math.ceil(attendee_count / 5)} sq ft).",
                "Provide free public water hydration refill stations with electrolyte replenishment.",
                "Stage dedicated on-site EMS cooling cots and ice-bath immersion tubs for heat stroke emergency treatment.",
                "Install industrial misting fans along main attendee queue lines and stage wings.",
            ],
        })
    elif high_median >= 85.0:
        hazards.append({
            "category": "HEAT",
            "level": "MODERATE",
            "title": "Elevated Warmth & Sun Exposure",
            "stat_callout": f"Typical Daytime High: {high_median}°F",
            "description": "Temperatures consistently reach mid-to-upper 80s during afternoon event hours.",
            "safeguards": [
                "Recommend sunscreen stations and shaded respite areas.",
                "Ensure event staff and volunteers rotate out of direct sunlight every 60 minutes.",
            ],
        })

    rain_pct = metrics["precip"]["rain_day_prob_pct"]
    heavy_rain_pct = metrics["precip"]["heavy_rain_prob_pct"]
    p90_rain = metrics["precip"]["p90_wet_day_volume_inches"]

    if heavy_rain_pct >= 10.0 or rain_pct >= 40.0:
        hazards.append({
            "category": "FLOORING",
            "level": "HIGH" if heavy_rain_pct >= 15.0 else "MODERATE",
            "title": "Ground Saturation, Turf Damage & Stage Footing Mud Sinking",
            "stat_callout": f"Rain Day Odds: {rain_pct}% (Heavy Downpours: {heavy_rain_pct}%, 90th Pct: {p90_rain} in)",
            "description": (
                f"High probability of precipitation ({rain_pct}%) with frequent convective downpours. "
                "Unprotected grass and soil quickly liquify into mud, immobilizing crowds, stranding production vehicles, "
                "and causing stage scaffolding footings to sink."
            ),
            "safeguards": [
                "Install heavy-duty interlocking pedestrian flooring (e.g. Pro-Grid, Terraplas, or plywood runners) across all high-traffic walkways.",
                "Require certified load-distributing mud sills (solid timber or steel base plates) under all stage uprights and tent poles.",
                "Verify venue drainage slope and ensure electrical cable ramps are elevated off natural drainage depressions.",
                "Secure emergency gravel/straw reserves and towing straps for production load-in/out vehicles.",
            ],
        })

    p90_gust = metrics["wind"]["p90_gust_mph"]
    pct_over_25 = metrics["wind"]["pct_days_over_25mph"]
    pct_over_35 = metrics["wind"]["pct_days_over_35mph"]

    if pct_over_35 >= 5.0 or p90_gust >= 30.0 or pct_over_25 >= 25.0:
        hazards.append({
            "category": "WIND",
            "level": "HIGH" if pct_over_35 >= 8.0 or p90_gust >= 35.0 else "MODERATE",
            "title": "Structural Convective Wind Gust & Canopy Ballast Risk",
            "stat_callout": f"90th Pct Gust: {p90_gust} mph ({pct_over_25}% of days exceed 25 mph)",
            "description": (
                f"Peak wind gusts reach {p90_gust} mph at the 90th percentile. "
                "Temporary pop-up canopies (rated 20-25 mph) and stage video walls/scrims act as sails, "
                "inducing structural tipping moments and truss deformation."
            ),
            "safeguards": [
                "Comply with ANSI E1.21 structural standards: minimum 40-50 lbs ballast per leg on pop-up canopies (no water jugs without certified ties).",
                "Stage structures must implement a certified high-wind action plan: lower video walls and line arrays at 30 mph; drop side banners at 35 mph.",
                "Mount continuous live digital anemometers at the highest structural elevation of the stage roof.",
            ],
        })

    low_p10 = metrics["temp_low"]["p10"]
    pct_freezing = metrics["temp_low"]["pct_freezing"]
    if pct_freezing >= 15.0 or low_p10 <= 32.0:
        hazards.append({
            "category": "COLD",
            "level": "HIGH" if low_p10 <= 25.0 else "MODERATE",
            "title": "Sub-Freezing Temperatures & Hypothermia Hazard",
            "stat_callout": f"10th Percentile Low: {low_p10}°F ({pct_freezing}% of nights drop below 32°F)",
            "description": (
                "Event dates historically encounter sub-freezing temperatures, increasing risks of "
                "attendee hypothermia, frozen potable water lines, and structural ice loading."
            ),
            "safeguards": [
                "Deploy enclosed, heated respite tents with certified external combustion indirect heaters (prevent carbon monoxide accumulation).",
                "Ensure stage roofs comply with structural snow load limits; install roof heating ropes or clearing rakes if wet snow is anticipated.",
                "Stock commercial salt and non-slip mats for entrance walkways and accessibility ramps.",
            ],
        })

    if enso_impact.get("tropical_impact") and "Heightened" in enso_impact["tropical_impact"]:
        hazards.append({
            "category": "TROPICAL",
            "level": "HIGH",
            "title": "La Niña Enhanced Atlantic Tropical Cyclone Threat",
            "stat_callout": f"ENSO Status: {enso_impact['enso_phase']}",
            "description": enso_impact["tropical_impact"],
            "safeguards": [
                "Establish a dedicated 5-day hurricane tracking liaison with local Emergency Management / NWS office.",
                "Define a 72-hour full event cancellation / structural teardown deadline before gale-force winds (39+ mph) arrive.",
            ],
        })

    return hazards


async def get_climatology_full_report(
    lat: float,
    lon: float,
    target_date_str: str,
    location_name: str = "",
    event_type: str = "Outdoor Event",
    structure_type: str = "Open Air",
    attendee_count: int = 100,
) -> dict[str, Any]:
    """Orchestrates historical climate data fetching, percentiles, ENSO analysis, and hazard evaluation."""
    try:
        t_date = datetime.date.fromisoformat(target_date_str)
    except Exception:
        t_date = datetime.datetime.now(datetime.UTC).date()

    month_name = _MONTH_NAMES[t_date.month - 1]

    enso_status, daily_series = await asyncio.gather(
        fetch_noaa_enso_status(),
        fetch_open_meteo_archive_series(lat, lon, years_back=15),
    )

    region = determine_us_region(lat, lon)
    enso_impact = get_regional_enso_teleconnection(region, t_date.month, enso_status["phase"])
    enso_impact["advisory_headline"] = enso_status.get("advisory_headline", "")
    enso_impact["data_source"] = enso_status.get("data_source", "noaa-cpc")

    annual_curve = derive_annual_curve(daily_series)
    records = extract_window_records(daily_series, target_date_str, window_days=14)

    if records:
        data_source = "open-meteo"
    else:
        data_source = "fallback"
        records = []
        for yr in range(2010, 2025):
            for d in range(-14, 15):
                records.append({
                    "date": f"{yr}-{t_date.month:02d}-15",
                    "year": yr,
                    "month": t_date.month,
                    "day": 15,
                    "t_max": 88.0 + (yr % 5),
                    "t_min": 72.0 + (yr % 4),
                    "precip": 0.15 if (yr + d) % 3 == 0 else 0.0,
                    "gust": 18.0 + ((yr * 3) % 15),
                })

    highs = [r["t_max"] for r in records]
    lows = [r["t_min"] for r in records]
    precips = [r["precip"] for r in records]
    gusts = [r["gust"] for r in records]

    wet_days = [p for p in precips if p >= 0.01]
    rain_prob = round((len(wet_days) / len(precips)) * 100.0, 1) if precips else 0.0
    heavy_rain_days = [p for p in precips if p >= 0.50]
    heavy_rain_prob = round((len(heavy_rain_days) / len(precips)) * 100.0, 1) if precips else 0.0

    days_over_90 = sum(1 for h in highs if h >= 90.0)
    pct_over_90 = round((days_over_90 / len(highs)) * 100.0, 1) if highs else 0.0
    days_over_95 = sum(1 for h in highs if h >= 95.0)
    pct_over_95 = round((days_over_95 / len(highs)) * 100.0, 1) if highs else 0.0

    days_over_25 = sum(1 for g in gusts if g >= 25.0)
    pct_over_25 = round((days_over_25 / len(gusts)) * 100.0, 1) if gusts else 0.0
    days_over_35 = sum(1 for g in gusts if g >= 35.0)
    pct_over_35 = round((days_over_35 / len(gusts)) * 100.0, 1) if gusts else 0.0

    days_freezing = sum(1 for low in lows if low <= 32.0)
    pct_freezing = round((days_freezing / len(lows)) * 100.0, 1) if lows else 0.0

    metrics = {
        "target_date": target_date_str,
        "month_name": month_name,
        "sample_size_days": len(records),
        "season_window": f"{month_name} ({t_date.strftime('%b %d')} ± 14 Days, 15-Year Historical Sample)",
        "temp_high": {
            "p10": calculate_percentile(highs, 10),
            "median": calculate_percentile(highs, 50),
            "p90": calculate_percentile(highs, 90),
            "mean": round(sum(highs) / len(highs), 1) if highs else 0.0,
            "record_max": round(max(highs), 1) if highs else 0.0,
            "pct_over_90": pct_over_90,
            "pct_over_95": pct_over_95,
        },
        "temp_low": {
            "p10": calculate_percentile(lows, 10),
            "median": calculate_percentile(lows, 50),
            "p90": calculate_percentile(lows, 90),
            "mean": round(sum(lows) / len(lows), 1) if lows else 0.0,
            "record_min": round(min(lows), 1) if lows else 0.0,
            "pct_freezing": pct_freezing,
        },
        "precip": {
            "rain_day_prob_pct": rain_prob,
            "heavy_rain_prob_pct": heavy_rain_prob,
            "median_wet_day_volume_inches": calculate_percentile(wet_days, 50) if wet_days else 0.0,
            "p90_wet_day_volume_inches": calculate_percentile(wet_days, 90) if wet_days else 0.0,
            "max_single_day_inches": round(max(precips), 2) if precips else 0.0,
        },
        "wind": {
            "median_gust_mph": calculate_percentile(gusts, 50),
            "p90_gust_mph": calculate_percentile(gusts, 90),
            "pct_days_over_25mph": pct_over_25,
            "pct_days_over_35mph": pct_over_35,
            "max_observed_gust_mph": round(max(gusts), 1) if gusts else 0.0,
        },
    }

    all_annual_highs = [m["avg_high"] for m in annual_curve]
    annual_min_high = min(all_annual_highs)
    annual_max_high = max(all_annual_highs)
    event_high = metrics["temp_high"]["median"]

    if annual_max_high > annual_min_high:
        heat_rank_pct = round(
            ((event_high - annual_min_high) / (annual_max_high - annual_min_high)) * 100.0
        )
        heat_rank_pct = max(0, min(100, heat_rank_pct))
    else:
        heat_rank_pct = 50

    if heat_rank_pct >= 85:
        annual_position_desc = (
            f"Hottest {max(1, 100 - heat_rank_pct)}% peak summer heat envelope of the entire year"
        )
    elif heat_rank_pct <= 15:
        annual_position_desc = (
            f"Coldest {max(1, heat_rank_pct)}% winter chill envelope of the entire year"
        )
    else:
        annual_position_desc = (
            f"Moderate transitional envelope ({heat_rank_pct}th percentile of annual warmth)"
        )

    hist_highs = generate_histogram_bins(highs, num_bins=8)
    hist_lows = generate_histogram_bins(lows, num_bins=8)
    hist_precip = generate_histogram_bins([p for p in precips if p >= 0.01], num_bins=6)

    hazards = evaluate_climatological_hazards(metrics, enso_impact, structure_type, attendee_count)

    return {
        "data_source": data_source,
        "location": location_name or f"Coordinates ({lat:.4f}, {lon:.4f})",
        "latitude": lat,
        "longitude": lon,
        "region": region,
        "target_date": target_date_str,
        "event_type": event_type,
        "structure_type": structure_type,
        "attendee_count": attendee_count,
        "annual_position_desc": annual_position_desc,
        "annual_curve": annual_curve,
        "target_month_index": t_date.month - 1,
        "metrics": metrics,
        "enso": enso_impact,
        "distributions": {
            "highs": hist_highs,
            "lows": hist_lows,
            "precip": hist_precip,
        },
        "hazards": hazards,
    }


def format_climatology_for_agent(report: dict[str, Any]) -> str:
    """Formats the comprehensive climatology report into clear markdown for the Gemini agent."""
    m = report["metrics"]
    enso = report["enso"]
    loc = report["location"]
    dt = report["target_date"]
    is_fallback = report.get("data_source") == "fallback"
    sample_days = m["sample_size_days"]
    source_desc = (
        "Synthetic Baseline Fallback (Open-Meteo archive temporarily unavailable)"
        if is_fallback
        else f"15-Year Open-Meteo Archive across {sample_days} Sample Days"
    )

    lines = [
        f"📊 **Long-Term Climatology & Seasonal Safeguard Report for {loc} on {dt}**",
        f"*(Data Source: {source_desc})*\n",
        f"**Annual Climate Envelope Position**: {report['annual_position_desc']}",
        f"**Region**: {report['region']} | **Target Season**: {enso['season']}\n",
        "### 🌡️ Temperature Distribution & Percentile Ranges",
        f"• **Daytime Highs**: Median **{m['temp_high']['median']}°F** | Expected Range (10th-90th Pct): **{m['temp_high']['p10']}°F to {m['temp_high']['p90']}°F**",
        f"  *Extreme Heat Threat*: {m['temp_high']['pct_over_90']}% of historical days exceeded 90°F ({m['temp_high']['pct_over_95']}% exceeded 95°F). Record High: {m['temp_high']['record_max']}°F.",
        f"• **Overnight Lows**: Median **{m['temp_low']['median']}°F** | Expected Range (10th-90th Pct): **{m['temp_low']['p10']}°F to {m['temp_low']['p90']}°F**",
        f"  *Freezing Threat*: {m['temp_low']['pct_freezing']}% of nights dropped below 32°F. Record Low: {m['temp_low']['record_min']}°F.\n",
        "### 🌧️ Rain, Precipitation & Downpour Frequencies",
        f"• **Rain Day Odds**: **{m['precip']['rain_day_prob_pct']}%** chance of measurable precipitation (≥0.01 in).",
        f"• **Heavy Downpour Probability**: **{m['precip']['heavy_rain_prob_pct']}%** chance of torrential rain exceeding 0.50 in.",
        f"• **Typical Wet Day Accumulation**: Median {m['precip']['median_wet_day_volume_inches']} in | 90th Percentile: **{m['precip']['p90_wet_day_volume_inches']} in**.\n",
        "### 💨 Wind Gusts & Temporary Structure Safety (ANSI E1.21)",
        f"• **Median Peak Gust**: {m['wind']['median_gust_mph']} mph | **90th Percentile Gust**: **{m['wind']['p90_gust_mph']} mph**",
        f"• **Canopy Advisory Threshold (25 mph)**: Exceeded on **{m['wind']['pct_days_over_25mph']}%** of days.",
        f"• **Stage Structural Threshold (35 mph)**: Exceeded on **{m['wind']['pct_days_over_35mph']}%** of days. Record Gust: {m['wind']['max_observed_gust_mph']} mph.\n",
        "### 🌊 ENSO (El Niño / La Niña) Teleconnection Analysis",
        f"• **Active ENSO Phase**: **{enso['enso_phase']}** ({enso.get('advisory_headline', '')})",
        f"• **Regional Anomaly Tendencies**: Temperature: {enso['temperature_anomaly']} | Rain: {enso['precipitation_anomaly']}",
    ]

    if enso.get("tropical_impact"):
        lines.append(f"• **Tropical Cyclone / Hurricane Impact**: {enso['tropical_impact']}")

    lines.append(f"• **Event Planning Guidance**: {enso['operational_action']}\n")

    lines.append("### 🛡️ Recommended Event Site Safeguards & Mitigations")
    for h in report["hazards"]:
        lines.append(f"• **[{h['level']}] {h['title']}** ({h['stat_callout']}):")
        for s in h["safeguards"]:
            lines.append(f"   - {s}")

    return "\n".join(lines)
