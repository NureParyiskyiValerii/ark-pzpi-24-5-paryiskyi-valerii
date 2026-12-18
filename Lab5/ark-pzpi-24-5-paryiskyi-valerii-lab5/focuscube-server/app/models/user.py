"""Users and their GDPR consents."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import ConsentType, UnitSystem, UserRole, pg_enum


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A registered person; owns tasks, modes, devices and focus sessions."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[UserRole] = mapped_column(pg_enum(UserRole, "user_role"), nullable=False, default=UserRole.USER)
    locale: Mapped[str] = mapped_column(String(5), nullable=False, default="uk")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Europe/Kyiv")
    unit_system: Mapped[UnitSystem] = mapped_column(
        pg_enum(UnitSystem, "unit_system"), nullable=False, default=UnitSystem.METRIC
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    consents: Mapped[list["Consent"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Consent(UUIDPrimaryKeyMixin, Base):
    """A record that a user granted (and possibly later revoked) a processing consent."""

    __tablename__ = "consents"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    consent_type: Mapped[ConsentType] = mapped_column(pg_enum(ConsentType, "consent_type"), nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="consents")
