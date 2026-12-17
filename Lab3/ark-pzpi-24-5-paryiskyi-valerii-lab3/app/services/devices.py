"""Device pairing, face configuration and the event ingestion pipeline."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.errors import AuthenticationError, NotFoundError, PermissionDeniedError, ValidationFailedError
from app.core.security import generate_device_token, generate_pairing_code, sha256_hex
from app.domain.clock import ClockEstimate, ClockSample, estimate_offset
from app.models import Device, DeviceEvent, FaceMapping, User
from app.models.enums import DeviceStatus
from app.repositories import (
    DeviceEventRepository,
    DeviceRepository,
    FocusSessionRepository,
    ModeRepository,
    PairingCodeRepository,
)
from app.schemas.common import PageParams
from app.schemas.device import DeviceEventIn, DevicePairRequest, DeviceUpdate, FaceMappingItem
from app.services.audit import AuditService
from app.services.settings import SettingsService
from app.services.timer import EventOutcome, TimerService


class DeviceService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.devices = DeviceRepository(session)
        self.codes = PairingCodeRepository(session)

    # ---------------------------------------------------------------- pairing
    def create_pairing_code(self, user: User) -> tuple[str, datetime]:
        """Generate a one-time code; only its hash is stored, the plain code is returned once."""
        code = generate_pairing_code()
        minutes = SettingsService(self.session).current().pairing_code_minutes
        expires_at = datetime.now(UTC) + timedelta(minutes=minutes)
        self.codes.create(user_id=user.id, code_hash=sha256_hex(code), expires_at=expires_at)
        self.session.commit()
        return code, expires_at

    def pair(self, data: DevicePairRequest) -> tuple[Device, str]:
        """Bind a device to the code owner and issue a fresh device token.

        Re-pairing an existing hardware id (e.g. after a factory reset) rotates its token.
        """
        now = datetime.now(UTC)
        pairing = self.codes.get_valid(sha256_hex(data.code), now)
        if pairing is None:
            raise AuthenticationError("invalid_pairing_code")
        token = generate_device_token()
        device = self.devices.get_by_hardware_id(data.hardware_id)
        if device is not None and device.status == DeviceStatus.BLOCKED:
            raise PermissionDeniedError("device_blocked")
        values = {
            "user_id": pairing.user_id,
            "device_type": data.device_type,
            "name": data.name,
            "firmware_version": data.firmware_version,
            "token_hash": sha256_hex(token),
            "status": DeviceStatus.ACTIVE,
            "last_seen_at": now,
        }
        if device is None:
            device = self.devices.create(hardware_id=data.hardware_id, **values)
        else:
            device = self.devices.update(device, values)
        self.codes.update(pairing, {"used_at": now, "device_id": device.id})
        self.session.commit()
        return device, token

    def authenticate(self, token: str | None) -> Device:
        """Resolve the ``X-Device-Token`` header into an active device."""
        device = self.devices.get_by_token_hash(sha256_hex(token)) if token else None
        if device is None:
            raise AuthenticationError("invalid_device_token")
        if device.status == DeviceStatus.BLOCKED:
            raise PermissionDeniedError("device_blocked")
        return device

    # ---------------------------------------------------------------- user side
    def get_owned(self, user: User, device_id: uuid.UUID) -> Device:
        device = self.devices.get_owned(device_id, user.id)
        if device is None:
            raise NotFoundError(entity="device")
        return device

    def list_owned(self, user: User, page: PageParams) -> tuple[list[Device], int]:
        return self.devices.list(
            filters=[Device.user_id == user.id],
            order_by=[Device.created_at.desc()],
            limit=page.limit,
            offset=page.offset,
        )

    def update(self, user: User, device_id: uuid.UUID, data: DeviceUpdate) -> Device:
        device = self.devices.update(self.get_owned(user, device_id), data.model_dump(exclude_unset=True))
        self.session.commit()
        return device

    def unpair(self, user: User, device_id: uuid.UUID) -> None:
        """Detach the device from the account and revoke its token; history stays in the archive."""
        device = self.get_owned(user, device_id)
        self.devices.update(device, {"user_id": None, "token_hash": None, "status": DeviceStatus.UNPAIRED})
        self.session.commit()

    def set_faces(self, user: User, device_id: uuid.UUID, items: list[FaceMappingItem]) -> Device:
        """Replace the whole face → mode table of a cube in one transaction."""
        device = self.get_owned(user, device_id)
        seen: set[int] = set()
        modes = ModeRepository(self.session)
        for item in items:
            if item.face_index in seen:
                raise ValidationFailedError("duplicate_face", face=item.face_index)
            seen.add(item.face_index)
            if modes.get_owned(item.mode_id, user.id) is None:
                raise ValidationFailedError("invalid_reference", entity="mode")
        device.face_mappings.clear()
        self.session.flush()
        device.face_mappings.extend(FaceMapping(face_index=i.face_index, mode_id=i.mode_id) for i in items)
        self.session.commit()
        self.session.refresh(device)
        return device

    # ---------------------------------------------------------------- administration
    def list_all(self, page: PageParams, status: DeviceStatus | None) -> tuple[list[Device], int]:
        filters = [Device.status == status] if status else []
        return self.devices.list(
            filters=filters, order_by=[Device.created_at.desc()], limit=page.limit, offset=page.offset
        )

    def set_status(self, device_id: uuid.UUID, status: DeviceStatus, admin: User, ip: str | None = None) -> Device:
        device = self.devices.get(device_id)
        if device is None:
            raise NotFoundError(entity="device")
        old = device.status
        device = self.devices.update(device, {"status": status})
        AuditService(self.session).log(
            admin, "device.status", "device", device.id, {"old": old.value, "new": status.value}, ip
        )
        self.session.commit()
        return device

    # ---------------------------------------------------------------- clock synchronisation
    def sync_clock(self, device: Device, samples: list[ClockSample]) -> ClockEstimate:
        """Estimate the device clock offset (NTP method) and store it for event time correction."""
        try:
            estimate = estimate_offset(samples)
        except ValueError as exc:
            details = [{"field": "samples", "message": str(exc)}]
            raise ValidationFailedError("validation_error", details=details) from exc
        self.devices.update(
            device,
            {
                "clock_offset_ms": estimate.offset_ms,
                "clock_delay_ms": estimate.delay_ms,
                "clock_synced_at": datetime.now(UTC),
            },
        )
        self.session.commit()
        return estimate


class EventService:
    """Stores raw events of a device and passes the new ones to the timer business logic."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.events = DeviceEventRepository(session)

    def ingest(self, device: Device, events: list[DeviceEventIn]) -> tuple[list[int], list[EventOutcome]]:
        """Save a batch idempotently, then interpret only the new events in device order.

        Device time is corrected by the measured clock offset of the device, so events of
        cubes with a drifting clock land on the server time line.
        """
        settings = SettingsService(self.session).current()
        if len(events) > settings.max_events_per_batch:
            raise ValidationFailedError("too_many_events", limit=settings.max_events_per_batch)
        offset = timedelta(milliseconds=device.clock_offset_ms)
        received = datetime.now(UTC)
        sessions = FocusSessionRepository(self.session)
        rows = []
        for event in events:
            if event.session_id is not None and (
                device.user_id is None or sessions.get_owned(event.session_id, device.user_id) is None
            ):
                raise ValidationFailedError("invalid_reference", entity="session")
            if event.device_time is None:  # a cube without a synchronised clock: use the server time
                rows.append({**event.model_dump(), "device_time": received, "corrected_time": received})
            else:
                rows.append({**event.model_dump(), "corrected_time": event.device_time + offset})
        accepted = sorted(self.events.insert_ignoring_duplicates(device.id, rows))
        stored = self.events.by_seq(device.id, accepted)
        outcomes = TimerService(self.session, settings).interpret_events(device, stored)
        device.last_seen_at = datetime.now(UTC)
        self.session.commit()
        return accepted, outcomes

    def list_for_device(self, device: Device, page: PageParams) -> tuple[list[DeviceEvent], int]:
        return self.events.list(
            filters=[DeviceEvent.device_id == device.id],
            order_by=[DeviceEvent.seq.desc()],
            limit=page.limit,
            offset=page.offset,
        )
