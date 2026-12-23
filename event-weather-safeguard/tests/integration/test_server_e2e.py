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

"""End-to-end integration tests for the unified SafeStageWX FastAPI server."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BASE_URL = "http://127.0.0.1:8000"
HEALTH_URL = f"{BASE_URL}/health"
CHAT_URL = f"{BASE_URL}/chat"
FEEDBACK_URL = f"{BASE_URL}/feedback"


def _log_output(pipe: Any, log_func: Any) -> None:
    for line in iter(pipe.readline, ""):
        log_func(line.strip())


def _start_server() -> subprocess.Popen[str]:
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.fast_api_app:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
    ]
    env = os.environ.copy()
    env["INTEGRATION_TEST"] = "TRUE"
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=env,
    )
    threading.Thread(
        target=_log_output, args=(process.stdout, logger.info), daemon=True
    ).start()
    threading.Thread(
        target=_log_output, args=(process.stderr, logger.error), daemon=True
    ).start()
    return process


def _wait_for_server(timeout: int = 45, interval: float = 0.5) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = httpx.get(HEALTH_URL, timeout=5.0)
            if response.status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(interval)
    return False


@pytest.fixture(scope="session")
def server_fixture() -> Iterator[subprocess.Popen[str]]:
    process = _start_server()
    if not _wait_for_server():
        process.terminate()
        process.wait(timeout=10)
        pytest.fail("Unified SafeStageWX server failed to start")
    try:
        yield process
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_health_and_frontend_served(server_fixture: subprocess.Popen[str]) -> None:
    health_res = httpx.get(HEALTH_URL, timeout=10.0)
    assert health_res.status_code == 200
    payload = health_res.json()
    assert payload["status"] == "ok"
    assert "model" in payload
    assert health_res.headers.get("x-content-type-options") == "nosniff"
    assert "x-frame-options" not in health_res.headers

    ui_res = httpx.get(BASE_URL + "/", timeout=10.0)
    assert ui_res.status_code == 200
    assert "SafeStageWX" in ui_res.text


def test_collect_feedback(server_fixture: subprocess.Popen[str]) -> None:
    feedback_data = {
        "score": 4,
        "user_id": f"test-user-{uuid.uuid4().hex[:8]}",
        "session_id": f"test-session-{uuid.uuid4().hex[:8]}",
        "text": "Great response!",
    }
    response = httpx.post(FEEDBACK_URL, json=feedback_data, timeout=10.0)
    assert response.status_code == 200
    assert response.json()["status"] == "success"


def test_chat_endpoint_contract(server_fixture: subprocess.Popen[str]) -> None:
    bad_res = httpx.post(CHAT_URL, json={"message": "", "user_id": "short"}, timeout=10.0)
    assert bad_res.status_code == 422

    res = httpx.post(
        CHAT_URL,
        json={
            "message": "Hello, what outdoor event safety capabilities do you offer?",
            "user_id": f"e2e-user-{uuid.uuid4().hex[:12]}",
        },
        timeout=60.0,
    )
    assert res.status_code == 200
    body = res.json()
    assert body.get("parts")
    assert any(p.get("text") for p in body["parts"])
