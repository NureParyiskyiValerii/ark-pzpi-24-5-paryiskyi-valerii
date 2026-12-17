"""Administration of system data: export, import, backups and monitoring.

The export is a self-describing JSON document::

    {"format": "focuscube-export", "version": 1, "created_at": ..., "sections": [...],
     "settings": {...}, "data": {"users": [...], "tasks": [...], ...}}

Import replaces the chosen sections inside ONE transaction: on any error nothing changes.
Tables are written in foreign-key order (``Base.metadata.sorted_tables``), values are
converted back to their column types (UUID, timestamps, dates, enums).
"""

import ipaddress
import json
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any

from sqlalchemy import Date, DateTime, Table, func, insert, select, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Session
from sqlalchemy.types import Uuid

from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationFailedError
from app.db.base import Base
from app.models import AuditLog, Device, DeviceEvent, FocusSession, SystemSetting, User
from app.models.enums import DeviceStatus, UserRole
from app.repositories import ACTIVE_STATES
from app.services.audit import AuditService
from app.services.settings import SettingsService

EXPORT_FORMAT = "focuscube-export"
EXPORT_VERSION = 1
SECTIONS = ("settings", "data")
BACKUP_NAME = re.compile(r"^focuscube-backup-\d{8}-\d{6}\.json$")
STARTED_AT = datetime.now(UTC)


def data_tables() -> list[Table]:
    """All application tables in dependency order, except settings (exported separately)."""
    return [t for t in Base.metadata.sorted_tables if t.name != SystemSetting.__tablename__]


def _to_json(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (uuid.UUID, ipaddress.IPv4Address, ipaddress.IPv6Address)):
        return str(value)
    return value


def _from_json(table: Table, row: dict[str, Any]) -> dict[str, Any]:
    """Restore Python values of one exported row according to the column types."""
    result = {}
    for column in table.columns:
        if column.name not in row:
            continue
        value = row[column.name]
        if value is not None:
            if isinstance(column.type, Uuid):
                value = uuid.UUID(value)
            elif isinstance(column.type, DateTime):
                value = datetime.fromisoformat(value)
            elif isinstance(column.type, Date):
                value = date.fromisoformat(value)
            elif isinstance(column.type, SAEnum) and column.type.enum_class is not None:
                value = column.type.enum_class(value)
        result[column.name] = value
    return result


class AdminDataService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------ export / import
    def export(self, sections: list[str]) -> dict[str, Any]:
        self._check_sections(sections)
        document: dict[str, Any] = {
            "format": EXPORT_FORMAT,
            "version": EXPORT_VERSION,
            "created_at": datetime.now(UTC).isoformat(),
            "sections": sections,
        }
        if "settings" in sections:
            document["settings"] = SettingsService(self.session).current().model_dump()
        if "data" in sections:
            document["data"] = {
                table.name: [
                    {k: _to_json(v) for k, v in row.items()} for row in self.session.execute(select(table)).mappings()
                ]
                for table in data_tables()
            }
        return document

    def import_document(
        self, document: dict[str, Any], sections: list[str], admin: User, ip: str | None = None
    ) -> dict[str, int]:
        """Replace the chosen sections atomically; returns the number of imported rows per table."""
        self._check_sections(sections)
        if document.get("format") != EXPORT_FORMAT or document.get("version") != EXPORT_VERSION:
            raise ValidationFailedError("invalid_import", detail="unknown format or version")
        missing = [s for s in sections if s not in document]
        if missing:
            raise ValidationFailedError("invalid_import", detail=f"no section {', '.join(missing)}")
        counts: dict[str, int] = {}
        try:
            if "data" in sections:
                counts = self._replace_data(document["data"])
            if "settings" in sections:
                SettingsService(self.session).replace_all(document["settings"])
                counts["system_settings"] = len(document["settings"])
        except (KeyError, TypeError, ValueError) as exc:
            self.session.rollback()
            raise ValidationFailedError("invalid_import", detail=str(exc)[:200]) from exc
        self.session.expire_all()  # identity map still holds pre-import objects
        actor = self.session.get(User, admin.id)  # absent if the imported data does not contain this admin
        AuditService(self.session).log(actor, "data.import", "system", details={"sections": sections, **counts}, ip=ip)
        self.session.commit()
        return counts

    def _replace_data(self, data: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
        tables = data_tables()
        names = ", ".join(f'"{t.name}"' for t in tables)
        self.session.execute(text(f"TRUNCATE {names} CASCADE"))
        counts = {}
        for table in tables:
            rows = [_from_json(table, row) for row in data.get(table.name, [])]
            if rows:
                self.session.execute(insert(table), rows)
            counts[table.name] = len(rows)
        self.session.flush()
        return counts

    @staticmethod
    def _check_sections(sections: list[str]) -> None:
        unknown = [s for s in sections if s not in SECTIONS]
        if not sections or unknown:
            raise ValidationFailedError("invalid_import", detail=f"sections must be a subset of {SECTIONS}")

    # ------------------------------------------------------------------ backups
    @staticmethod
    def backup_dir() -> Path:
        path = Path(get_settings().backup_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def create_backup(self, admin: User, ip: str | None = None) -> dict[str, Any]:
        """Write a full export (settings + data) to a timestamped file on the server."""
        name = f"focuscube-backup-{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
        # logged first, so that the backup itself contains the record of its creation
        AuditService(self.session).log(admin, "backup.create", "backup", details={"name": name}, ip=ip)
        self.session.flush()
        document = self.export(list(SECTIONS))
        path = self.backup_dir() / name
        path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        self.session.commit()
        return self._describe(path)

    def list_backups(self) -> list[dict[str, Any]]:
        files = sorted(self.backup_dir().glob("focuscube-backup-*.json"), reverse=True)
        return [self._describe(p) for p in files if BACKUP_NAME.match(p.name)]

    def backup_path(self, name: str) -> Path:
        """Resolve a backup by name; the strict pattern prevents path traversal."""
        path = self.backup_dir() / name
        if not BACKUP_NAME.match(name) or not path.is_file():
            raise NotFoundError(entity="backup")
        return path

    def restore_backup(self, name: str, admin: User, ip: str | None = None) -> dict[str, int]:
        document = json.loads(self.backup_path(name).read_text(encoding="utf-8"))
        counts = self.import_document(document, list(SECTIONS), admin, ip)
        actor = self.session.get(User, admin.id)
        AuditService(self.session).log(actor, "backup.restore", "backup", details={"name": name}, ip=ip)
        self.session.commit()
        return counts

    @staticmethod
    def _describe(path: Path) -> dict[str, Any]:
        stat = path.stat()
        return {"name": path.name, "size_bytes": stat.st_size, "created_at": datetime.fromtimestamp(stat.st_mtime, UTC)}

    # ------------------------------------------------------------------ monitoring
    def monitoring(self) -> dict[str, Any]:
        """Current load and health of the system for the administrator dashboard."""
        now = datetime.now(UTC)

        def count(model: type, *where: Any) -> int:
            return self.session.scalar(select(func.count()).select_from(model).where(*where)) or 0

        outcomes = dict(
            self.session.execute(
                select(DeviceEvent.outcome, func.count())
                .where(DeviceEvent.received_at >= now - timedelta(hours=24))
                .group_by(DeviceEvent.outcome)
            ).all()
        )
        return {
            "generated_at": now,
            "uptime_seconds": round((now - STARTED_AT).total_seconds()),
            "database_size_bytes": self.session.scalar(text("SELECT pg_database_size(current_database())")),
            "users": {
                "total": count(User),
                "active": count(User, User.is_active.is_(True)),
                "admins": count(User, User.role == UserRole.ADMIN),
                "new_last_7_days": count(User, User.created_at >= now - timedelta(days=7)),
            },
            "devices": {
                "active": count(Device, Device.status == DeviceStatus.ACTIVE),
                "blocked": count(Device, Device.status == DeviceStatus.BLOCKED),
                "seen_last_24h": count(Device, Device.last_seen_at >= now - timedelta(hours=24)),
            },
            "sessions": {
                "active_now": count(FocusSession, FocusSession.state.in_(ACTIVE_STATES)),
                "started_last_24h": count(FocusSession, FocusSession.started_at >= now - timedelta(hours=24)),
            },
            "events": {
                "last_hour": count(DeviceEvent, DeviceEvent.received_at >= now - timedelta(hours=1)),
                "last_24h": sum(outcomes.values()),
                "by_outcome_24h": {str(k): v for k, v in outcomes.items()},
            },
            "audit_records_last_24h": count(AuditLog, AuditLog.created_at >= now - timedelta(hours=24)),
        }
