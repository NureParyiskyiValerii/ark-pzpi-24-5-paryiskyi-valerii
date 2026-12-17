"""Schemas of the administration endpoints."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import ORMModel


class SettingRead(BaseModel):
    key: str
    value: Any
    default: Any
    description: str | None


class AuditLogRead(ORMModel):
    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    details: dict[str, Any]
    ip_address: str | None
    created_at: datetime

    @field_validator("ip_address", mode="before")
    @classmethod
    def ip_as_text(cls, value: Any) -> str | None:
        return None if value is None else str(value)


class BackupRead(BaseModel):
    name: str
    size_bytes: int
    created_at: datetime


class ImportResult(BaseModel):
    imported: dict[str, int] = Field(description="Кількість імпортованих рядків за таблицями")
