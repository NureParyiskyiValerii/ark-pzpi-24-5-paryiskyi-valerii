"""Generic data-access layer: CRUD operations shared by every repository."""

import uuid
from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.db.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """CRUD for one ORM model.

    Repositories never commit: the service layer decides where a business
    transaction ends, so several repository calls can be committed atomically.
    """

    model: type[ModelT]

    def __init__(self, session: Session) -> None:
        self.session = session

    # ----------------------------------------------------------------- read
    def get(self, entity_id: uuid.UUID) -> ModelT | None:
        """Return the row with the given primary key or ``None``."""
        return self.session.get(self.model, entity_id)

    def get_owned(self, entity_id: uuid.UUID, user_id: uuid.UUID) -> ModelT | None:
        """Return the row only if it belongs to ``user_id`` (prevents reading other users' data)."""
        stmt = select(self.model).where(self.model.id == entity_id, self.model.user_id == user_id)
        return self.session.scalar(stmt)

    def list(
        self,
        *,
        filters: Sequence[Any] = (),
        order_by: Sequence[Any] = (),
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ModelT], int]:
        """Return one page of rows matching ``filters`` and the total number of matches."""
        base: Select = select(self.model).where(*filters)
        total = self.session.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self.session.scalars(base.order_by(*order_by).limit(limit).offset(offset)).all()
        return list(rows), total

    # ----------------------------------------------------------------- write
    def add(self, entity: ModelT) -> ModelT:
        """Stage a new entity and flush so that server defaults (id, timestamps) are populated."""
        self.session.add(entity)
        self.session.flush()
        self.session.refresh(entity)
        return entity

    def create(self, **values: Any) -> ModelT:
        """Build and stage a new entity from keyword values."""
        return self.add(self.model(**values))

    def update(self, entity: ModelT, values: dict[str, Any]) -> ModelT:
        """Apply partial changes (only the keys present in ``values``)."""
        for field, value in values.items():
            setattr(entity, field, value)
        self.session.flush()
        self.session.refresh(entity)
        return entity

    def delete(self, entity: ModelT) -> None:
        """Delete an entity; dependent rows follow the ON DELETE rules of the schema."""
        self.session.delete(entity)
        self.session.flush()
