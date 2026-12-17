"""Endpoints for devices: user-side management and the device gateway (authenticated by X-Device-Token)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import CurrentDevice, CurrentUser, DbSession
from app.domain.clock import ClockSample
from app.schemas.common import Page, PageParams, page_params
from app.schemas.device import (
    ClockSyncRequest,
    ClockSyncResult,
    DeviceConfig,
    DeviceEventBatch,
    DeviceEventBatchResult,
    DeviceEventRead,
    DevicePairRequest,
    DevicePairResponse,
    DeviceRead,
    DeviceTimeResponse,
    DeviceUpdate,
    EventOutcomeRead,
    FaceMappingItem,
    FaceMappingRead,
    PairingCodeRead,
)
from app.services.devices import DeviceService, EventService

devices_router = APIRouter(prefix="/devices", tags=["Пристрої (керування користувачем)"])
gateway_router = APIRouter(prefix="/device", tags=["Шлюз IoT-пристрою"])
Paging = Annotated[PageParams, Depends(page_params)]


@devices_router.post(
    "/pairing-codes",
    response_model=PairingCodeRead,
    status_code=status.HTTP_201_CREATED,
    summary="Отримати одноразовий код прив’язки",
)
def create_pairing_code(user: CurrentUser, db: DbSession):
    code, expires_at = DeviceService(db).create_pairing_code(user)
    return PairingCodeRead(code=code, expires_at=expires_at)


@devices_router.get("", response_model=Page[DeviceRead], summary="Мої пристрої")
def list_devices(user: CurrentUser, db: DbSession, page: Paging):
    items, total = DeviceService(db).list_owned(user, page)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@devices_router.get("/{device_id}", response_model=DeviceRead, summary="Отримати пристрій")
def get_device(device_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return DeviceService(db).get_owned(user, device_id)


@devices_router.patch("/{device_id}", response_model=DeviceRead, summary="Перейменувати пристрій")
def update_device(device_id: uuid.UUID, data: DeviceUpdate, user: CurrentUser, db: DbSession):
    return DeviceService(db).update(user, device_id, data)


@devices_router.delete(
    "/{device_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Відв’язати пристрій і відкликати його токен"
)
def unpair_device(device_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    DeviceService(db).unpair(user, device_id)


@devices_router.get("/{device_id}/faces", response_model=list[FaceMappingRead], summary="Призначення граней кубика")
def get_faces(device_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return DeviceService(db).get_owned(user, device_id).face_mappings


@devices_router.put(
    "/{device_id}/faces", response_model=list[FaceMappingRead], summary="Замінити призначення граней кубика"
)
def set_faces(device_id: uuid.UUID, items: list[FaceMappingItem], user: CurrentUser, db: DbSession):
    return DeviceService(db).set_faces(user, device_id, items).face_mappings


@devices_router.get("/{device_id}/events", response_model=Page[DeviceEventRead], summary="Сирий журнал подій пристрою")
def list_device_events(device_id: uuid.UUID, user: CurrentUser, db: DbSession, page: Paging):
    device = DeviceService(db).get_owned(user, device_id)
    items, total = EventService(db).list_for_device(device, page)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


# ------------------------------------------------------------------ device gateway
@gateway_router.post(
    "/pair",
    response_model=DevicePairResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Прив’язати пристрій за кодом (викликає сам пристрій)",
)
def pair_device(data: DevicePairRequest, db: DbSession):
    device, token = DeviceService(db).pair(data)
    return DevicePairResponse(device_id=device.id, device_token=token)


@gateway_router.get("/config", response_model=DeviceConfig, summary="Отримати налаштування граней і час сервера")
def get_device_config(device: CurrentDevice):
    return DeviceConfig(device_id=device.id, faces=device.face_mappings, server_time=datetime.now(UTC))


@gateway_router.post("/events", response_model=DeviceEventBatchResult, summary="Надіслати пакет подій")
def ingest_events(batch: DeviceEventBatch, device: CurrentDevice, db: DbSession):
    """Ідемпотентно: події з уже відомим `seq` відкидаються як дублікати.

    Нові події застосовуються до фокус-сесії через автомат станів у порядку `seq`.
    """
    accepted, outcomes = EventService(db).ingest(device, batch.events)
    return DeviceEventBatchResult(
        accepted=len(accepted),
        duplicates=len(batch.events) - len(accepted),
        accepted_seq=accepted,
        outcomes=[
            EventOutcomeRead(seq=o.seq, outcome=o.outcome, session_id=o.session_id, state=o.state) for o in outcomes
        ],
    )


@gateway_router.get("/time", response_model=DeviceTimeResponse, summary="Позначки часу сервера для синхронізації")
def device_time(_: CurrentDevice):
    received_at = datetime.now(UTC)
    return DeviceTimeResponse(received_at=received_at, sent_at=datetime.now(UTC))


@gateway_router.post("/clock-sync", response_model=ClockSyncResult, summary="Оцінити зсув годинника пристрою")
def clock_sync(data: ClockSyncRequest, device: CurrentDevice, db: DbSession):
    """Пристрій надсилає кілька вимірів (t0, t1, t2, t3); сервер оцінює зсув методом NTP."""
    samples = [ClockSample(s.t0, s.t1, s.t2, s.t3) for s in data.samples]
    estimate = DeviceService(db).sync_clock(device, samples)
    return ClockSyncResult(
        offset_ms=estimate.offset_ms,
        delay_ms=estimate.delay_ms,
        error_bound_ms=estimate.error_bound_ms,
        samples_used=estimate.samples_used,
    )
