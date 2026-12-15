"""Schemas for devices, pairing, cube faces and device events."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field

from app.models.enums import DeviceStatus, DeviceType, EventType
from app.schemas.common import ORMModel
from app.schemas.planning import ModeRead


class PairingCodeRead(BaseModel):
    code: str = Field(description="Одноразовий 6-значний код; показується лише один раз")
    expires_at: datetime


class DevicePairRequest(BaseModel):
    """Sent by the device itself (no user token) together with the code the user generated."""

    hardware_id: Annotated[str, Field(min_length=4, max_length=64, description="MAC-адреса або серійний номер")]
    code: Annotated[str, Field(pattern=r"^\d{6}$")]
    device_type: DeviceType = DeviceType.CUBE
    name: Annotated[str, Field(min_length=1, max_length=100)] = "FocusCube"
    firmware_version: Annotated[str, Field(max_length=20)] | None = None


class DevicePairResponse(BaseModel):
    device_id: uuid.UUID
    device_token: str = Field(description="Секрет пристрою для заголовка X-Device-Token; показується один раз")


class DeviceRead(ORMModel):
    id: uuid.UUID
    hardware_id: str
    device_type: DeviceType
    name: str
    firmware_version: str | None
    status: DeviceStatus
    clock_offset_ms: int
    last_seen_at: datetime | None
    created_at: datetime


class DeviceUpdate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None


class DeviceAdminUpdate(BaseModel):
    status: DeviceStatus


class FaceMappingItem(BaseModel):
    face_index: Annotated[int, Field(ge=1, le=6)]
    mode_id: uuid.UUID


class FaceMappingRead(ORMModel):
    face_index: int
    mode: ModeRead


class DeviceConfig(BaseModel):
    """What the cube downloads after start-up: its faces and the server clock."""

    device_id: uuid.UUID
    faces: list[FaceMappingRead]
    server_time: datetime


class DeviceEventIn(BaseModel):
    seq: Annotated[int, Field(ge=0, description="Монотонний порядковий номер події на пристрої")]
    event_type: EventType
    device_time: datetime
    payload: dict[str, Any] = Field(default_factory=dict)
    session_id: uuid.UUID | None = None


class DeviceEventBatch(BaseModel):
    events: list[DeviceEventIn]


class DeviceEventBatchResult(BaseModel):
    accepted: int = Field(description="Скільки подій збережено")
    duplicates: int = Field(description="Скільки подій відкинуто як повтори")
    accepted_seq: list[int]


class DeviceEventRead(ORMModel):
    id: uuid.UUID
    seq: int
    event_type: EventType
    payload: dict[str, Any]
    device_time: datetime
    corrected_time: datetime | None
    received_at: datetime
    session_id: uuid.UUID | None
