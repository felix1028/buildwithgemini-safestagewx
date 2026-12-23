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

from __future__ import annotations

import datetime
import json

import httpx
import pytest

from app import climatology
from app.climatology import (
    calculate_percentile,
    determine_us_region,
    evaluate_climatological_hazards,
    format_climatology_for_agent,
    generate_histogram_bins,
    get_climatology_full_report,
    get_regional_enso_teleconnection,
)


def _build_synthetic_open_meteo_payload(start_year: int = 2020, end_year: int = 2024) -> dict:
    times: list[str] = []
    t_maxs: list[float] = []
    t_mins: list[float] = []
    precips: list[float] = []
    gusts: list[float] = []

    d = datetime.date(start_year, 1, 1)
    end = datetime.date(end_year, 12, 31)
    idx = 0
    while d <= end:
        times.append(d.isoformat())
        # Seasonal temperature curve peaking in summer (July/August)
        seasonal = 72.0 + 22.0 * (1.0 - abs(d.month - 7.5) / 6.0)
        t_maxs.append(round(seasonal + (idx % 6), 1))
        t_mins.append(round(seasonal - 16.0 + (idx % 4), 1))
        precips.append(0.6 if idx % 5 == 0 else (0.05 if idx % 2 == 0 else 0.0))
        gusts.append(36.0 if idx % 10 == 0 else 22.0 + (idx % 8))
        d += datetime.timedelta(days=1)
        idx += 1

    return {
        "daily": {
            "time": times,
            "temperature_2m_max": t_maxs,
            "temperature_2m_min": t_mins,
            "precipitation_sum": precips,
            "wind_gusts_10m_max": gusts,
        }
    }


@pytest.fixture(autouse=True)
def _reset_climatology_caches():
    climatology._ARCHIVE_CACHE.clear()
    climatology._ENSO_CACHE.clear()
    yield
    climatology._ARCHIVE_CACHE.clear()
    climatology._ENSO_CACHE.clear()


def test_calculate_percentile():
    data = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]
    p10 = calculate_percentile(data, 10)
    p50 = calculate_percentile(data, 50)
    p90 = calculate_percentile(data, 90)

    assert p10 == 19.0
    assert p50 == 55.0
    assert p90 == 91.0


def test_determine_us_region():
    assert determine_us_region(32.0008, -80.9735) == "Southeast"
    assert determine_us_region(30.2672, -97.7431) == "Gulf Coast"
    assert determine_us_region(41.8781, -87.6298) == "Midwest / Ohio Valley"
    assert determine_us_region(47.6062, -122.3321) == "Pacific Northwest"
    assert determine_us_region(34.0522, -118.2437) == "California"


def test_regional_enso_teleconnection():
    la_nina_aug = get_regional_enso_teleconnection("Southeast", 8, "La Niña Advisory")
    assert "Heightened" in la_nina_aug["tropical_impact"]
    assert "tropical" in la_nina_aug["tropical_impact"].lower()

    el_nino_aug = get_regional_enso_teleconnection("Southeast", 8, "El Niño Advisory")
    assert "Reduced" in el_nino_aug["tropical_impact"]

    el_nino_jan = get_regional_enso_teleconnection("Southeast", 1, "El Niño Advisory")
    assert "wetter" in el_nino_jan["precipitation_anomaly"].lower()


def test_generate_histogram_bins():
    data = [70.0, 72.0, 75.0, 80.0, 85.0, 88.0, 92.0, 95.0, 98.0]
    bins = generate_histogram_bins(data, num_bins=4)
    assert len(bins["labels"]) == 4
    assert len(bins["counts"]) == 4
    assert sum(bins["counts"]) == len(data)


def test_evaluate_climatological_hazards():
    mock_metrics = {
        "season_window": "August",
        "temp_high": {
            "p10": 82.0,
            "median": 91.0,
            "p90": 96.5,
            "pct_over_90": 65.0,
            "pct_over_95": 25.0,
        },
        "temp_low": {
            "p10": 70.0,
            "median": 75.0,
            "p90": 80.0,
            "pct_freezing": 0.0,
        },
        "precip": {
            "rain_day_prob_pct": 45.0,
            "heavy_rain_prob_pct": 14.0,
            "p90_wet_day_volume_inches": 0.85,
        },
        "wind": {
            "median_gust_mph": 18.0,
            "p90_gust_mph": 31.5,
            "pct_days_over_25mph": 28.0,
            "pct_days_over_35mph": 6.0,
        },
    }
    mock_enso = {
        "tropical_impact": "Heightened Atlantic Tropical Cyclone",
        "enso_phase": "La Niña",
    }

    hazards = evaluate_climatological_hazards(
        mock_metrics, mock_enso, structure_type="Stage Scaffolding", attendee_count=250
    )
    categories = [h["category"] for h in hazards]

    assert "HEAT" in categories
    assert "FLOORING" in categories
    assert "WIND" in categories
    assert "TROPICAL" in categories


@pytest.mark.asyncio
async def test_single_open_meteo_fetch_and_cache_reuse(monkeypatch):
    archive_payload = _build_synthetic_open_meteo_payload()
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        assert request.headers.get("user-agent") == climatology.USER_AGENT
        if "archive-api.open-meteo.com" in url:
            return httpx.Response(200, json=archive_payload)
        if "oni.ascii.txt" in url:
            return httpx.Response(200, text="SEAS YR TOTAL ANOM\nJJA 2026 27.0 -0.7\n")
        if "ensodisc.shtml" in url:
            return httpx.Response(
                200,
                text="ENSO Alert System Status:</font><span>La Niña Advisory</span>",
            )
        return httpx.Response(404)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(climatology, "get_http_client", lambda: mock_client)

    try:
        report1 = await get_climatology_full_report(
            lat=32.0008,
            lon=-80.9735,
            target_date_str="2026-08-13",
            location_name="Savannah, GA",
            attendee_count=100,
        )
        assert report1["data_source"] == "open-meteo"
        assert report1["region"] == "Southeast"
        assert len(report1["annual_curve"]) == 12
        assert len(report1["hazards"]) >= 1
        assert sum(1 for u in calls if "archive-api.open-meteo.com" in u) == 1

        # Changing date, location label, structure, and attendees reuses the same cached archive!
        report2 = await get_climatology_full_report(
            lat=32.0012,
            lon=-80.9741,
            target_date_str="2026-01-15",
            location_name="Different Label",
            structure_type="Enclosed Tent",
            attendee_count=500,
        )
        assert report2["data_source"] == "open-meteo"
        assert report2["target_date"] == "2026-01-15"
        assert sum(1 for u in calls if "archive-api.open-meteo.com" in u) == 1

        formatted = format_climatology_for_agent(report1)
        assert "Long-Term Climatology" in formatted
        assert "15-Year Open-Meteo Archive" in formatted
        assert "ENSO" in formatted
    finally:
        await mock_client.aclose()


@pytest.mark.asyncio
async def test_outage_returns_tagged_fallback_and_never_caches(monkeypatch):
    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text=json.dumps({"error": "upstream down"}))

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(failing_handler))
    monkeypatch.setattr(climatology, "get_http_client", lambda: mock_client)

    try:
        report = await get_climatology_full_report(
            lat=32.0008,
            lon=-80.9735,
            target_date_str="2026-08-13",
            location_name="Savannah, GA",
        )
        assert report["data_source"] == "fallback"
        assert report["enso"]["data_source"] == "fallback"
        assert len(climatology._ARCHIVE_CACHE) == 0
        assert len(climatology._ENSO_CACHE) == 0

        formatted = format_climatology_for_agent(report)
        assert "Synthetic Baseline Fallback" in formatted
    finally:
        await mock_client.aclose()


def test_archive_cache_lru_eviction():
    for i in range(climatology.ARCHIVE_CACHE_MAX + 5):
        climatology._archive_cache_set((float(i), 0.0), {"idx": i})

    assert len(climatology._ARCHIVE_CACHE) == climatology.ARCHIVE_CACHE_MAX
    assert (0.0, 0.0) not in climatology._ARCHIVE_CACHE
    assert (float(climatology.ARCHIVE_CACHE_MAX + 4), 0.0) in climatology._ARCHIVE_CACHE
