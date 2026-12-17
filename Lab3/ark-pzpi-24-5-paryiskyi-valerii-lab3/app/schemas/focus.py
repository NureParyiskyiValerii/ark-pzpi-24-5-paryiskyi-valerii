"""Schemas for focus sessions, their intervals and plan suggestions."""

import uuid
from datetime import date, datetime
from enum import StrEnum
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


class SessionStart(BaseModel):
    mode_id: uuid.UUID
    task_id: uuid.UUID | None = None
    note: str | None = None


class TimerCommand(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    COMPLETE = "complete"
    ABANDON = "abandon"


class DayFocus(BaseModel):
    date: date
    focus_seconds: int


class TaskFocus(BaseModel):
    task_id: uuid.UUID | None
    title: str | None
    focus_seconds: int


class FocusStatsRead(BaseModel):
    """Statistics of a period; overlapping sessions are counted once (union of intervals)."""

    period_start: date
    period_end: date
    focus_seconds: int = Field(description="Час фокусу без подвійного врахування перекриттів")
    break_seconds: int
    naive_focus_seconds: int = Field(description="Проста сума тривалостей (з перекриттями) – для порівняння")
    overlap_seconds: int = Field(description="Скільки часу було б пораховано двічі")
    sessions_total: int
    sessions_completed: int
    sessions_abandoned: int
    completion_rate: float
    pauses_total: int
    break_ratio: float = Field(description="Час перерв / час фокусу")
    daily_mean_seconds: int
    daily_median_seconds: int
    daily_stdev_seconds: int
    longest_streak_days: int
    focus_by_day: list[DayFocus]
    focus_by_task: list[TaskFocus]


class PlanGenerateRequest(BaseModel):
    period_start: date
    period_end: date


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
