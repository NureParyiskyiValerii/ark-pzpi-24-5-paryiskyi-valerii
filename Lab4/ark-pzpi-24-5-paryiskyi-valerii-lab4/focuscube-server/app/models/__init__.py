"""Import every model so that ``Base.metadata`` knows all tables (needed by Alembic)."""

from app.models.device import Device, DeviceEvent, FaceMapping, PairingCode
from app.models.focus import FocusSession, SessionInterval
from app.models.planning import Mode, Project, Task
from app.models.system import AuditLog, PlanSuggestion, SystemSetting
from app.models.user import Consent, User

__all__ = [
    "AuditLog",
    "Consent",
    "Device",
    "DeviceEvent",
    "FaceMapping",
    "FocusSession",
    "Mode",
    "PairingCode",
    "PlanSuggestion",
    "Project",
    "SessionInterval",
    "SystemSetting",
    "Task",
    "User",
]
