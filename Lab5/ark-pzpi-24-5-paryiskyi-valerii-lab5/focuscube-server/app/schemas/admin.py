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


class CertificateRead(BaseModel):
    subject: str
    common_name: str | None
    issuer: str
    self_signed: bool
    names: list[str] = Field(description="Імена й адреси з розширення Subject Alternative Name")
    not_before: datetime
    not_after: datetime
    days_left: int
    expires_soon: bool = Field(description="Менше 30 днів до завершення строку дії")
    serial_number: str
    sha256_fingerprint: str
    key_type: str
    key_matches: bool = Field(description="Закритий ключ відповідає сертифікату")


class SigningKeyRead(BaseModel):
    kid: str
    source: str = Field(description="environment – змінна JWT_SECRET, file – ключ, створений ротацією")
    created_at: datetime | None
    retired_at: datetime | None
    active: bool = Field(description="Цим ключем підписуються нові токени")
    verifies_until: datetime | None = Field(description="До цього часу ключ ще перевіряє видані ним токени")
