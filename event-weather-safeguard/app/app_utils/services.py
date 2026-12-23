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

"""Process-wide in-memory ADK session, artifact, and memory services.

Zero cloud/GCP dependencies: runs cleanly in free-tier containers (Render Free
Web Service, local dev) with pure in-memory storage.
"""

from __future__ import annotations

import functools

from google.adk.artifacts import InMemoryArtifactService
from google.adk.cli.service_registry import get_service_registry
from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
from google.adk.sessions.in_memory_session_service import InMemorySessionService

SESSION_SERVICE_URI = "shared://session"
ARTIFACT_SERVICE_URI = "shared://artifact"
MEMORY_SERVICE_URI = "shared://memory"


@functools.cache
def get_session_service() -> InMemorySessionService:
    """Process-wide in-memory session service."""
    return InMemorySessionService()


@functools.cache
def get_artifact_service() -> InMemoryArtifactService:
    """Process-wide in-memory artifact service."""
    return InMemoryArtifactService()


@functools.cache
def get_memory_service() -> InMemoryMemoryService:
    """Process-wide in-memory memory service."""
    return InMemoryMemoryService()


_registry = get_service_registry()
_registry.register_session_service("shared", lambda uri, **kw: get_session_service())
_registry.register_artifact_service("shared", lambda uri, **kw: get_artifact_service())
_registry.register_memory_service("shared", lambda uri, **kw: get_memory_service())
