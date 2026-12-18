"""Shared schema building blocks."""

from typing import Annotated, Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel, ConfigDict, StringConstraints

T = TypeVar("T")

HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]


class ORMModel(BaseModel):
    """Base for response models that are read directly from ORM objects."""

    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    """A page of results with the total count, used by every list endpoint."""

    items: list[T]
    total: int
    limit: int
    offset: int


class PageParams(BaseModel):
    """Pagination query parameters."""

    limit: int = 50
    offset: int = 0


def page_params(
    limit: Annotated[int, Query(ge=1, le=200, description="Кількість записів на сторінці")] = 50,
    offset: Annotated[int, Query(ge=0, description="Зсув від початку списку")] = 0,
) -> PageParams:
    """FastAPI dependency that validates ``limit``/``offset``."""
    return PageParams(limit=limit, offset=offset)
