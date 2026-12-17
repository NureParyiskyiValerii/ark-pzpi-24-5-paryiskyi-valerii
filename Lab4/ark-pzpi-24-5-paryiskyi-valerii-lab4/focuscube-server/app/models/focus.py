"""Focus sessions and the actual running intervals between pauses."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import SessionSource, SessionState, pg_enum


class FocusSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One timer run (work, break, meeting...) optionally bound to a task and a device."""

    __tablename__ = "focus_sessions"
    __table_args__ = (
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ended_after_started"),
        CheckConstraint("planned_duration_seconds >= 0", name="planned_duration_non_negative"),
        # At most a few active sessions per user: a partial index makes "find the active one" instant
        Index(
            "ix_focus_sessions_user_active",
            "user_id",
            postgresql_where=text("state IN ('running', 'paused', 'on_break')"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), index=True)
    mode_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("modes.id"), nullable=False, index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"), index=True)
    source: Mapped[SessionSource] = mapped_column(pg_enum(SessionSource, "session_source"), nullable=False)
    state: Mapped[SessionState] = mapped_column(
        pg_enum(SessionState, "session_state"), nullable=False, default=SessionState.RUNNING
    )
    planned_duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    # When and by whom the state last changed – used by the conflict rule and to ignore stale events
    last_transition_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_transition_source: Mapped[SessionSource | None] = mapped_column(pg_enum(SessionSource, "session_source"))

    intervals: Mapped[list["SessionInterval"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", order_by="SessionInterval.started_at"
    )


class SessionInterval(UUIDPrimaryKeyMixin, Base):
    """A continuous running span of a session; a pause closes the current interval."""

    __tablename__ = "session_intervals"
    __table_args__ = (CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ended_after_started"),)

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("focus_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    session: Mapped[FocusSession] = relationship(back_populates="intervals")
