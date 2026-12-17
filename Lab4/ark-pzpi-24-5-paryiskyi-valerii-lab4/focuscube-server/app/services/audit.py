"""Audit log: who did what and when. Written inside the same transaction as the change itself."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog, User
from app.repositories import AuditLogRepository
from app.schemas.common import PageParams


class AuditService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.logs = AuditLogRepository(session)

    def log(
        self,
        actor: User | None,
        action: str,
        entity_type: str,
        entity_id: uuid.UUID | None = None,
        details: dict[str, Any] | None = None,
        ip: str | None = None,
    ) -> AuditLog:
        """Stage an audit record; the caller commits it together with the audited change."""
        return self.logs.create(
            actor_id=actor.id if actor else None,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details or {},
            ip_address=ip,
        )

    def search(
        self,
        page: PageParams,
        *,
        action: str | None = None,
        actor_id: uuid.UUID | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> tuple[list[AuditLog], int]:
        """Newest records first, filtered by action prefix (e.g. ``settings``), actor and time."""
        filters = []
        if action:
            filters.append(AuditLog.action.startswith(action))
        if actor_id:
            filters.append(AuditLog.actor_id == actor_id)
        if date_from:
            filters.append(AuditLog.created_at >= date_from)
        if date_to:
            filters.append(AuditLog.created_at < date_to)
        return self.logs.list(
            filters=filters, order_by=[AuditLog.created_at.desc()], limit=page.limit, offset=page.offset
        )
