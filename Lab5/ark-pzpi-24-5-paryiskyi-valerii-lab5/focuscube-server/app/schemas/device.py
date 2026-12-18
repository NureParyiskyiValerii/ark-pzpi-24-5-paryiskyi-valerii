"""Schemas for devices, pairing, cube faces and device events."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field

from app.models.enums import DeviceStatus, DeviceType, EventType, SessionState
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
    clock_delay_ms: int | None
    clock_synced_at: datetime | None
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


class DeviceSettings(BaseModel):
    """Behaviour of the cube that the owner tunes from the server; stored on the device after download."""

    led_brightness: Annotated[int, Field(ge=0, le=100, description="Яскравість індикатора, %")] = 60
    buzzer_volume: Annotated[int, Field(ge=0, le=100, description="Гучність зумера, % (0 – без звуку)")] = 50
    tilt_threshold_deg: Annotated[int, Field(ge=5, le=45, description="Допустиме відхилення грані від вертикалі")] = 20
    stable_hold_ms: Annotated[int, Field(ge=200, le=5000, description="Скільки грань має бути нерухомою")] = 800
    long_press_ms: Annotated[int, Field(ge=500, le=5000, description="Від якої тривалості дотик довгий")] = 1500
    sync_interval_s: Annotated[int, Field(ge=5, le=3600, description="Як часто надсилати журнал подій")] = 15
    clock_sync_interval_s: Annotated[int, Field(ge=60, le=86400, description="Як часто синхронізувати годинник")] = 600


class DeviceSettingsUpdate(BaseModel):
    """Partial update: only the fields that are present change."""

    led_brightness: Annotated[int, Field(ge=0, le=100)] | None = None
    buzzer_volume: Annotated[int, Field(ge=0, le=100)] | None = None
    tilt_threshold_deg: Annotated[int, Field(ge=5, le=45)] | None = None
    stable_hold_ms: Annotated[int, Field(ge=200, le=5000)] | None = None
    long_press_ms: Annotated[int, Field(ge=500, le=5000)] | None = None
    sync_interval_s: Annotated[int, Field(ge=5, le=3600)] | None = None
    clock_sync_interval_s: Annotated[int, Field(ge=60, le=86400)] | None = None


class DeviceSettingsRead(BaseModel):
    settings: DeviceSettings
    config_version: str = Field(
        description="Хеш конфігурації, змінюється з будь-якою зміною граней, режимів чи налаштувань"
    )


class DeviceConfig(BaseModel):
    """What the cube downloads after start-up or a config change: faces with modes, settings and the server clock."""

    device_id: uuid.UUID
    config_version: str
    faces: list[FaceMappingRead]
    settings: DeviceSettings
    server_time: datetime


class DeviceEventIn(BaseModel):
    seq: Annotated[int, Field(ge=0, description="Монотонний порядковий номер події на пристрої")]
    event_type: EventType
    device_time: datetime | None = Field(
        default=None, description="Час події за годинником пристрою; якщо не вказано – час отримання сервером"
    )
    payload: dict[str, Any] = Field(default_factory=dict)
    session_id: uuid.UUID | None = None


class DeviceEventBatch(BaseModel):
    events: list[DeviceEventIn]


class EventOutcomeRead(BaseModel):
    seq: int
    outcome: str = Field(description="Як подію застосовано: session_started, paused, running, completed, stale...")
    session_id: uuid.UUID | None = None
    state: SessionState | None = None


class DeviceEventBatchResult(BaseModel):
    accepted: int = Field(description="Скільки подій збережено")
    duplicates: int = Field(description="Скільки подій відкинуто як повтори")
    accepted_seq: list[int]
    outcomes: list[EventOutcomeRead] = Field(default_factory=list, description="Результат обробки кожної нової події")
    config_version: str | None = Field(default=None, description="Поточна версія конфігурації пристрою")


class DeviceTimeResponse(BaseModel):
    """Server timestamps t1 (request received) and t2 (response sent) for clock synchronisation."""

    received_at: datetime
    sent_at: datetime
    config_version: str | None = Field(default=None, description="Поточна версія конфігурації пристрою")


class ClockSampleIn(BaseModel):
    t0: datetime = Field(description="Пристрій надіслав запит (годинник пристрою)")
    t1: datetime = Field(description="Сервер отримав запит")
    t2: datetime = Field(description="Сервер надіслав відповідь")
    t3: datetime = Field(description="Пристрій отримав відповідь (годинник пристрою)")


class ClockSyncRequest(BaseModel):
    samples: Annotated[list[ClockSampleIn], Field(min_length=1, max_length=20)]


class ClockSyncResult(BaseModel):
    offset_ms: int = Field(description="Наскільки годинник сервера випереджає годинник пристрою, мс")
    delay_ms: int = Field(description="Найменша затримка обміну, мс")
    error_bound_ms: int = Field(description="Межа похибки оцінки, мс")
    samples_used: int


class DeviceEventRead(ORMModel):
    id: uuid.UUID
    seq: int
    event_type: EventType
    payload: dict[str, Any]
    device_time: datetime
    corrected_time: datetime | None
    received_at: datetime
    outcome: str | None
    session_id: uuid.UUID | None
