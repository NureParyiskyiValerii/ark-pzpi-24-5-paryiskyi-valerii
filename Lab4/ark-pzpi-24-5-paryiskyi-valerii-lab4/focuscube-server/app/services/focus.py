"""Focus sessions: CRUD with reference checks (timer control lives in ``app.services.timer``)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.core.errors import ConflictError, ValidationFailedError
from app.models import FocusSession, SessionInterval
from app.repositories import (
    DeviceRepository,
    FocusSessionRepository,
    ModeRepository,
    SessionIntervalRepository,
    TaskRepository,
)
from app.schemas.common import PageParams
from app.schemas.focus import SessionIntervalIn
from app.services.base import OwnedResourceService


class FocusSessionService(OwnedResourceService[FocusSession]):
    repository_class = FocusSessionRepository
    entity_name = "session"

    def validate(self, user_id: uuid.UUID, values: dict[str, Any]) -> None:
        """Every referenced task, mode and device must belong to the same user."""
        references = (
            ("task_id", TaskRepository, "task"),
            ("mode_id", ModeRepository, "mode"),
            ("device_id", DeviceRepository, "device"),
        )
        for field, repo_cls, entity in references:
            ref_id = values.get(field)
            if ref_id is not None and repo_cls(self.session).get_owned(ref_id, user_id) is None:
                raise ValidationFailedError("invalid_reference", entity=entity)

    def create(self, user_id: uuid.UUID, data: BaseModel) -> FocusSession:
        values = data.model_dump()
        self.validate(user_id, values)
        if values["id"] is None:
            values.pop("id")
        elif self.repository.get(values["id"]) is not None:
            raise ConflictError("conflict", detail="session id already exists")
        if values["planned_duration_seconds"] is None:
            values["planned_duration_seconds"] = ModeRepository(self.session).get(values["mode_id"]).duration_seconds
        session = self.repository.create(user_id=user_id, **values)
        # A session created as running starts its first interval immediately.
        if session.ended_at is None:
            SessionIntervalRepository(self.session).create(session_id=session.id, started_at=session.started_at)
        self.session.commit()
        self.session.refresh(session)
        return session

    def list_filtered(
        self,
        user_id: uuid.UUID,
        page: PageParams,
        *,
        task_id: uuid.UUID | None,
        date_from: datetime | None,
        date_to: datetime | None,
    ) -> tuple[list[FocusSession], int]:
        filters = []
        if task_id:
            filters.append(FocusSession.task_id == task_id)
        if date_from:
            filters.append(FocusSession.started_at >= date_from)
        if date_to:
            filters.append(FocusSession.started_at < date_to)
        return self.list(user_id, page, filters, order_by=[FocusSession.started_at.desc()])

    def add_interval(self, user_id: uuid.UUID, session_id: uuid.UUID, data: SessionIntervalIn) -> SessionInterval:
        session = self.get(user_id, session_id)
        if data.started_at < session.started_at:
            raise ValidationFailedError("validation_error")
        interval = SessionIntervalRepository(self.session).create(session_id=session.id, **data.model_dump())
        self.session.commit()
        return interval

    def task_titles(self, user_id: uuid.UUID, task_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
        """Titles of the user's tasks for the statistics report."""
        tasks = TaskRepository(self.session)
        return {t: task.title for t in task_ids if (task := tasks.get_owned(t, user_id)) is not None}
