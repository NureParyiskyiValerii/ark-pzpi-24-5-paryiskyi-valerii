"""Projects, tasks and timer modes – what the user focuses on and how."""

import uuid
from datetime import date

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import ModeType, TaskStatus, pg_enum

HEX_COLOR_CHECK = "~ '^#[0-9A-Fa-f]{6}$'"


class Project(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A named group of tasks (e.g. a university course or a client)."""

    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        CheckConstraint(f"color {HEX_COLOR_CHECK}", name="color_hex"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    color: Mapped[str] = mapped_column(String(7), nullable=False, default="#4F81BD")
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    tasks: Mapped[list["Task"]] = relationship(back_populates="project")


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A unit of work that focus sessions are spent on."""

    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("priority BETWEEN 1 AND 3", name="priority_range"),
        CheckConstraint("estimated_minutes IS NULL OR estimated_minutes > 0", name="estimate_positive"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[TaskStatus] = mapped_column(
        pg_enum(TaskStatus, "task_status"), nullable=False, default=TaskStatus.TODO
    )
    priority: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    due_date: Mapped[date | None] = mapped_column(Date)
    estimated_minutes: Mapped[int | None] = mapped_column(Integer)

    project: Mapped[Project | None] = relationship(back_populates="tasks")


class Mode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A timer mode (work, break, meeting...) that can be assigned to a cube face."""

    __tablename__ = "modes"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        CheckConstraint("duration_seconds >= 0", name="duration_non_negative"),
        CheckConstraint(f"led_color {HEX_COLOR_CHECK}", name="led_color_hex"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    mode_type: Mapped[ModeType] = mapped_column(pg_enum(ModeType, "mode_type"), nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    led_color: Mapped[str] = mapped_column(String(7), nullable=False, default="#FF0000")
    sound: Mapped[str] = mapped_column(String(30), nullable=False, default="beep")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
