"""System parameters that an administrator can change at runtime without a redeploy.

Defaults live in ``SystemSettings``; the ``system_settings`` table stores only overridden
values. Every change is validated by Pydantic (types and bounds) and written to the audit log.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ValidationFailedError
from app.models import SystemSetting, User
from app.services.audit import AuditService


class SystemSettings(BaseModel):
    """All system parameters with their defaults, bounds and descriptions."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    registration_open: bool = Field(True, description="Чи дозволена реєстрація нових користувачів")
    conflict_window_seconds: int = Field(
        5, ge=0, le=60, description="Вікно, протягом якого дія на кубику має пріоритет над командою клієнта, с"
    )
    completion_threshold: float = Field(
        0.9, ge=0.5, le=1.0, description="Частка запланованого часу, після якої перервана сесія вважається завершеною"
    )
    max_events_per_batch: int = Field(
        default_factory=lambda: get_settings().max_events_per_batch,
        ge=10,
        le=5000,
        description="Максимум подій в одному пакеті від пристрою",
    )
    pairing_code_minutes: int = Field(
        default_factory=lambda: get_settings().pairing_code_minutes,
        ge=1,
        le=60,
        description="Строк дії коду прив’язки пристрою, хв",
    )
    streak_min_focus_minutes: int = Field(
        25, ge=1, le=480, description="Мінімум фокусу за день, щоб день зараховувався до серії, хв"
    )
    stats_history_days: int = Field(14, ge=7, le=90, description="Глибина історії для оцінки денної ємності плану, дні")
    llm_provider: Literal["stub", "ollama"] = Field(
        "stub", description="Джерело підсумків: вбудований шаблон або локальна модель Ollama"
    )
    llm_model: str = Field("llama3.2:3b", min_length=1, max_length=50, description="Модель Ollama")


class SettingsService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def current(self) -> SystemSettings:
        """Defaults overridden by the values stored in the database."""
        stored = {row.key: row.value for row in self.session.query(SystemSetting).all()}
        known = {k: v for k, v in stored.items() if k in SystemSettings.model_fields}
        return SystemSettings(**known)

    def describe(self) -> list[dict[str, Any]]:
        """Settings with their current value, default and description (for the admin panel)."""
        current = self.current()
        defaults = SystemSettings()
        return [
            {
                "key": name,
                "value": getattr(current, name),
                "default": getattr(defaults, name),
                "description": info.description,
            }
            for name, info in SystemSettings.model_fields.items()
        ]

    def update(self, admin: User, changes: dict[str, Any], ip: str | None = None) -> SystemSettings:
        """Validate and save the changed parameters in one transaction, logging old and new values."""
        unknown = sorted(set(changes) - set(SystemSettings.model_fields))
        if unknown:
            raise ValidationFailedError("unknown_setting", key=", ".join(unknown))
        before = self.current()
        try:
            after = before.model_copy(update={}, deep=True)
            for key, value in changes.items():
                setattr(after, key, value)  # validate_assignment checks type and bounds
        except ValidationError as exc:
            details = [{"field": str(e["loc"][-1]), "message": e["msg"]} for e in exc.errors()]
            raise ValidationFailedError("validation_error", details=details) from exc
        diff = {}
        for key in changes:
            old, new = getattr(before, key), getattr(after, key)
            if old != new:
                self.session.merge(SystemSetting(key=key, value=new, updated_by=admin.id))
                diff[key] = {"old": old, "new": new}
        if diff:
            AuditService(self.session).log(admin, "settings.update", "system_settings", details=diff, ip=ip)
        self.session.commit()
        return after

    def replace_all(self, values: dict[str, Any]) -> None:
        """Overwrite stored settings (used by import); values are validated as a whole."""
        validated = SystemSettings(**{k: v for k, v in values.items() if k in SystemSettings.model_fields})
        self.session.query(SystemSetting).delete()
        defaults = SystemSettings()
        for key in SystemSettings.model_fields:
            if getattr(validated, key) != getattr(defaults, key):
                self.session.add(SystemSetting(key=key, value=getattr(validated, key)))
