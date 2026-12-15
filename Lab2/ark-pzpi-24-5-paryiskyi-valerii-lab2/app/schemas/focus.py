"""Schemas for focus sessions, their intervals and plan suggestions."""

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.models.enums import PlanStatus, SessionSource, SessionState
from app.schemas.common import ORMModel


class SessionIntervalIn(BaseModel):
    started_at: datetime
    ended_at: datetime | None = None

    @model_validator(mode="after")
    def check_order(self) -> "SessionIntervalIn":
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at must not be earlier than started_at")
        return self


class SessionIntervalRead(ORMModel):
    id: uuid.UUID
    started_at: datetime
    ended_at: datetime | None


class FocusSessionCreate(BaseModel):
    id: uuid.UUID | None = Field(default=None, description="Можна передати UUID, створений клієнтом офлайн")
    mode_id: uuid.UUID
    task_id: uuid.UUID | None = None
    device_id: uuid.UUID | None = None
    source: SessionSource = SessionSource.WEB
    state: SessionState = SessionState.RUNNING
    planned_duration_seconds: int | None = Field(default=None, ge=0, description="За замовчуванням – тривалість режиму")
    started_at: datetime
    ended_at: datetime | None = None
    note: str | None = None

    @model_validator(mode="after")
    def check_order(self) -> "FocusSessionCreate":
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at must not be earlier than started_at")
        return self


class FocusSessionUpdate(BaseModel):
    task_id: uuid.UUID | None = None
    state: SessionState | None = None
    ended_at: datetime | None = None
    note: str | None = None


class FocusSessionRead(ORMModel):
    id: uuid.UUID
    mode_id: uuid.UUID
    task_id: uuid.UUID | None
    device_id: uuid.UUID | None
    source: SessionSource
    state: SessionState
    planned_duration_seconds: int
    started_at: datetime
    ended_at: datetime | None
    note: str | None
    created_at: datetime
    updated_at: datetime


class FocusSessionDetail(FocusSessionRead):
    intervals: list[SessionIntervalRead]


class PlanSuggestionRead(ORMModel):
    id: uuid.UUID
    period_start: date
    period_end: date
    summary: str
    plan: dict[str, Any]
    status: PlanStatus
    model_name: str
    created_at: datetime
    decided_at: datetime | None
