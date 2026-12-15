"""Schemas for projects, tasks and timer modes."""

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, Field

from app.models.enums import ModeType, TaskStatus
from app.schemas.common import HexColor, ORMModel

Name100 = Annotated[str, Field(min_length=1, max_length=100)]


# ------------------------------------------------------------------ projects
class ProjectCreate(BaseModel):
    name: Name100
    color: HexColor = "#4F81BD"


class ProjectUpdate(BaseModel):
    name: Name100 | None = None
    color: HexColor | None = None
    is_archived: bool | None = None


class ProjectRead(ORMModel):
    id: uuid.UUID
    name: str
    color: str
    is_archived: bool
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------ tasks
class TaskCreate(BaseModel):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    description: str | None = None
    project_id: uuid.UUID | None = None
    status: TaskStatus = TaskStatus.TODO
    priority: Annotated[int, Field(ge=1, le=3)] = 2
    due_date: date | None = None
    estimated_minutes: Annotated[int, Field(gt=0)] | None = None


class TaskUpdate(BaseModel):
    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    description: str | None = None
    project_id: uuid.UUID | None = None
    status: TaskStatus | None = None
    priority: Annotated[int, Field(ge=1, le=3)] | None = None
    due_date: date | None = None
    estimated_minutes: Annotated[int, Field(gt=0)] | None = None


class TaskRead(ORMModel):
    id: uuid.UUID
    title: str
    description: str | None
    project_id: uuid.UUID | None
    status: TaskStatus
    priority: int
    due_date: date | None
    estimated_minutes: int | None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------ modes
class ModeCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=50)]
    mode_type: ModeType
    duration_seconds: Annotated[int, Field(ge=0, le=24 * 3600)]
    led_color: HexColor = "#FF0000"
    sound: Annotated[str, Field(max_length=30)] = "beep"
    is_default: bool = False


class ModeUpdate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=50)] | None = None
    mode_type: ModeType | None = None
    duration_seconds: Annotated[int, Field(ge=0, le=24 * 3600)] | None = None
    led_color: HexColor | None = None
    sound: Annotated[str, Field(max_length=30)] | None = None
    is_default: bool | None = None


class ModeRead(ORMModel):
    id: uuid.UUID
    name: str
    mode_type: ModeType
    duration_seconds: int
    led_color: str
    sound: str
    is_default: bool
    created_at: datetime
    updated_at: datetime
