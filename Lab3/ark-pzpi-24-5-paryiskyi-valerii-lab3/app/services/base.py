"""Reusable service for resources that belong to exactly one user."""

import uuid
from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.db.base import Base
from app.repositories.base import BaseRepository
from app.schemas.common import PageParams

ModelT = TypeVar("ModelT", bound=Base)


class OwnedResourceService(Generic[ModelT]):
    """CRUD with ownership checks: a user can only see and change their own rows.

    Subclasses set ``repository_class`` and ``entity_name`` and may override
    ``validate`` to check references (e.g. that a task's project is also theirs).
    """

    repository_class: type[BaseRepository[ModelT]]
    entity_name: str

    def __init__(self, session: Session) -> None:
        self.session = session
        self.repository = self.repository_class(session)

    def get(self, user_id: uuid.UUID, entity_id: uuid.UUID) -> ModelT:
        """Return the user's entity or raise 404 (also for other users' ids – no information leak)."""
        entity = self.repository.get_owned(entity_id, user_id)
        if entity is None:
            raise NotFoundError(entity=self.entity_name)
        return entity

    def list(
        self, user_id: uuid.UUID, page: PageParams, filters: Sequence[Any] = (), order_by: Sequence[Any] = ()
    ) -> tuple[list[ModelT], int]:
        model = self.repository.model
        return self.repository.list(
            filters=[model.user_id == user_id, *filters],
            order_by=order_by or [model.created_at.desc()],
            limit=page.limit,
            offset=page.offset,
        )

    def create(self, user_id: uuid.UUID, data: BaseModel) -> ModelT:
        values = data.model_dump()
        self.validate(user_id, values)
        entity = self.repository.create(user_id=user_id, **values)
        self.session.commit()
        return entity

    def update(self, user_id: uuid.UUID, entity_id: uuid.UUID, data: BaseModel) -> ModelT:
        entity = self.get(user_id, entity_id)
        values = data.model_dump(exclude_unset=True)
        self.validate(user_id, values)
        entity = self.repository.update(entity, values)
        self.session.commit()
        return entity

    def delete(self, user_id: uuid.UUID, entity_id: uuid.UUID) -> None:
        entity = self.get(user_id, entity_id)
        self.before_delete(entity)
        self.repository.delete(entity)
        self.session.commit()

    # ---------------------------------------------------------------- hooks
    def validate(self, user_id: uuid.UUID, values: dict[str, Any]) -> None:
        """Check business rules before a create/update. Default: nothing to check."""

    def before_delete(self, entity: ModelT) -> None:
        """Check business rules before a delete. Default: nothing to check."""
