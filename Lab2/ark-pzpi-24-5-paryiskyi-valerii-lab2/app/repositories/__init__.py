"""Concrete repositories – one per aggregate, with queries specific to that table."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert

from app.models import (
    AuditLog,
    Consent,
    Device,
    DeviceEvent,
    FaceMapping,
    FocusSession,
    Mode,
    PairingCode,
    PlanSuggestion,
    Project,
    SessionInterval,
    Task,
    User,
)
from app.models.enums import ConsentType
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    def get_by_email(self, email: str) -> User | None:
        """Case-insensitive lookup used by registration and login."""
        return self.session.scalar(select(User).where(User.email == email.lower()))


class ConsentRepository(BaseRepository[Consent]):
    model = Consent

    def get_active(self, user_id: uuid.UUID, consent_type: ConsentType) -> Consent | None:
        """Return the currently valid (not revoked) consent of the given type."""
        stmt = select(Consent).where(
            Consent.user_id == user_id, Consent.consent_type == consent_type, Consent.revoked_at.is_(None)
        )
        return self.session.scalar(stmt)


class ProjectRepository(BaseRepository[Project]):
    model = Project


class TaskRepository(BaseRepository[Task]):
    model = Task


class ModeRepository(BaseRepository[Mode]):
    model = Mode

    def is_used_by_sessions(self, mode_id: uuid.UUID) -> bool:
        """True if at least one focus session references the mode (it must not be deleted then)."""
        return bool(self.session.scalar(select(exists().where(FocusSession.mode_id == mode_id))))


class DeviceRepository(BaseRepository[Device]):
    model = Device

    def get_by_hardware_id(self, hardware_id: str) -> Device | None:
        return self.session.scalar(select(Device).where(Device.hardware_id == hardware_id))

    def get_by_token_hash(self, token_hash: str) -> Device | None:
        return self.session.scalar(select(Device).where(Device.token_hash == token_hash))


class PairingCodeRepository(BaseRepository[PairingCode]):
    model = PairingCode

    def get_valid(self, code_hash: str, now: datetime) -> PairingCode | None:
        """Return an unused, not yet expired code with the given hash."""
        stmt = select(PairingCode).where(
            PairingCode.code_hash == code_hash, PairingCode.used_at.is_(None), PairingCode.expires_at > now
        )
        return self.session.scalar(stmt)


class FaceMappingRepository(BaseRepository[FaceMapping]):
    model = FaceMapping


class DeviceEventRepository(BaseRepository[DeviceEvent]):
    model = DeviceEvent

    def insert_ignoring_duplicates(self, device_id: uuid.UUID, events: list[dict[str, Any]]) -> list[int]:
        """Bulk insert events; rows whose ``(device_id, seq)`` already exists are skipped by PostgreSQL.

        Returns the sequence numbers that were actually stored.
        """
        if not events:
            return []
        rows = [{"device_id": device_id, **event} for event in events]
        stmt = (
            insert(DeviceEvent)
            .values(rows)
            .on_conflict_do_nothing(index_elements=[DeviceEvent.device_id, DeviceEvent.seq])
            .returning(DeviceEvent.seq)
        )
        return list(self.session.scalars(stmt).all())


class FocusSessionRepository(BaseRepository[FocusSession]):
    model = FocusSession


class SessionIntervalRepository(BaseRepository[SessionInterval]):
    model = SessionInterval


class PlanSuggestionRepository(BaseRepository[PlanSuggestion]):
    model = PlanSuggestion


class AuditLogRepository(BaseRepository[AuditLog]):
    model = AuditLog
