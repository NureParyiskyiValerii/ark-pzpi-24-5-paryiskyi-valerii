"""IoT cubes / mobile clients, pairing codes, face assignments and the raw event archive."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.models.enums import DeviceStatus, DeviceType, EventType, pg_enum
from app.models.planning import Mode


class Device(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A FocusCube (ESP32) or a mobile client that reports events to the server."""

    __tablename__ = "devices"

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    hardware_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    device_type: Mapped[DeviceType] = mapped_column(pg_enum(DeviceType, "device_type"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    token_hash: Mapped[str | None] = mapped_column(String(255))
    firmware_version: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[DeviceStatus] = mapped_column(
        pg_enum(DeviceStatus, "device_status"), nullable=False, default=DeviceStatus.UNPAIRED
    )
    clock_offset_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    clock_delay_ms: Mapped[int | None] = mapped_column(Integer)
    clock_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    face_mappings: Mapped[list["FaceMapping"]] = relationship(
        back_populates="device", cascade="all, delete-orphan", order_by="FaceMapping.face_index"
    )


class PairingCode(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A short-lived one-time code a user generates to bind a new device to the account."""

    __tablename__ = "pairing_codes"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"))
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FaceMapping(UUIDPrimaryKeyMixin, Base):
    """Assignment of a timer mode to one of the six faces of a cube."""

    __tablename__ = "face_mappings"
    __table_args__ = (
        UniqueConstraint("device_id", "face_index"),
        CheckConstraint("face_index BETWEEN 1 AND 6", name="face_index_range"),
    )

    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    mode_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("modes.id", ondelete="CASCADE"), nullable=False, index=True)
    face_index: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    device: Mapped[Device] = relationship(back_populates="face_mappings")
    mode: Mapped[Mode] = relationship()


class DeviceEvent(UUIDPrimaryKeyMixin, Base):
    """Raw, append-only archive of everything a device reported.

    ``(device_id, seq)`` is unique: a batch re-sent after a lost connection is
    silently ignored instead of producing duplicates.
    """

    __tablename__ = "device_events"
    __table_args__ = (
        UniqueConstraint("device_id", "seq"),
        CheckConstraint("seq >= 0", name="seq_non_negative"),
    )

    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("focus_sessions.id", ondelete="SET NULL"), index=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[EventType] = mapped_column(pg_enum(EventType, "event_type"), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    device_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    corrected_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # How the business logic interpreted the event: applied, stale, no_session, unmapped_face...
    outcome: Mapped[str | None] = mapped_column(String(30))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
