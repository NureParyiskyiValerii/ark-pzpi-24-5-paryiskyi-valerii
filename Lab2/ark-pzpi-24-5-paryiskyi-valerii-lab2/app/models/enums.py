"""Domain enumerations stored in PostgreSQL as native ENUM types."""

from enum import StrEnum

from sqlalchemy import Enum as SAEnum


class UserRole(StrEnum):
    USER = "user"
    ADMIN = "admin"


class UnitSystem(StrEnum):
    METRIC = "metric"
    IMPERIAL = "imperial"


class ConsentType(StrEnum):
    DATA_PROCESSING = "data_processing"
    LLM_PROCESSING = "llm_processing"


class TaskStatus(StrEnum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    ARCHIVED = "archived"


class ModeType(StrEnum):
    WORK = "work"
    SHORT_BREAK = "short_break"
    LONG_BREAK = "long_break"
    MEETING = "meeting"
    STUDY = "study"
    IDLE = "idle"


class DeviceType(StrEnum):
    CUBE = "cube"
    MOBILE = "mobile"


class DeviceStatus(StrEnum):
    UNPAIRED = "unpaired"
    ACTIVE = "active"
    BLOCKED = "blocked"


class SessionSource(StrEnum):
    CUBE = "cube"
    MOBILE = "mobile"
    WEB = "web"


class SessionState(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    ON_BREAK = "on_break"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


class EventType(StrEnum):
    FACE_CHANGED = "face_changed"
    TAP = "tap"
    LONG_PRESS = "long_press"
    TIMER_FINISHED = "timer_finished"
    SESSION_STARTED = "session_started"
    SESSION_PAUSED = "session_paused"
    SESSION_RESUMED = "session_resumed"
    SESSION_COMPLETED = "session_completed"


class PlanStatus(StrEnum):
    DRAFT = "draft"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


def pg_enum(enum_cls: type[StrEnum], name: str) -> SAEnum:
    """Map a Python enum to a named PostgreSQL ENUM that stores the lower-case values."""
    return SAEnum(enum_cls, name=name, values_callable=lambda members: [m.value for m in members])
