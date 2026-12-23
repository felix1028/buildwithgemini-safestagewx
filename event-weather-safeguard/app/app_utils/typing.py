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

import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class EventContext(BaseModel):
    """Validated user event metadata passed automatically from the UI."""

    title: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=200)
    date: str | None = Field(default=None, pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    time: str | None = Field(default=None, max_length=20)
    guests: int | None = Field(default=None, ge=0, le=500000)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    warning_radius_miles: int | None = Field(default=None, ge=1, le=100)
    structure_type: str | None = Field(default=None, max_length=60)


class ChatRequest(BaseModel):
    """Validated payload for the /chat endpoint."""

    message: str = Field(..., min_length=1, max_length=2000)
    user_id: str = Field(..., pattern=r"^[a-zA-Z0-9_-]{8,64}$")
    event_context: EventContext | None = None

    @field_validator("message")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message must not be blank.")
        return cleaned


class Feedback(BaseModel):
    """Represents bounded user feedback for a conversation."""

    score: int | float = Field(..., ge=0, le=5, allow_inf_nan=False)
    text: str | None = Field(default="", max_length=1000)
    log_type: Literal["feedback"] = "feedback"
    service_name: Literal["simple-agent"] = "simple-agent"
    user_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        pattern=r"^[a-zA-Z0-9_-]{1,64}$",
    )
    session_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        pattern=r"^[a-zA-Z0-9_-]{1,64}$",
    )
