"""Endpoints: focus sessions, their intervals and LLM plan suggestions."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.common import Page, PageParams, page_params
from app.schemas.focus import (
    FocusSessionCreate,
    FocusSessionDetail,
    FocusSessionRead,
    FocusSessionUpdate,
    PlanSuggestionRead,
    SessionIntervalIn,
    SessionIntervalRead,
)
from app.services.focus import FocusSessionService, PlanSuggestionService

sessions_router = APIRouter(prefix="/sessions", tags=["Фокус-сесії"])
plans_router = APIRouter(prefix="/plans", tags=["Підсумки та плани"])
Paging = Annotated[PageParams, Depends(page_params)]


@sessions_router.get("", response_model=Page[FocusSessionRead], summary="Історія сесій з фільтрами")
def list_sessions(
    user: CurrentUser,
    db: DbSession,
    page: Paging,
    task_id: uuid.UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
):
    items, total = FocusSessionService(db).list_filtered(
        user.id, page, task_id=task_id, date_from=date_from, date_to=date_to
    )
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@sessions_router.post(
    "",
    response_model=FocusSessionDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Створити сесію (у т. ч. з UUID, згенерованим офлайн)",
)
def create_session(data: FocusSessionCreate, user: CurrentUser, db: DbSession):
    return FocusSessionService(db).create(user.id, data)


@sessions_router.get("/{session_id}", response_model=FocusSessionDetail, summary="Сесія разом з інтервалами")
def get_session(session_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return FocusSessionService(db).get(user.id, session_id)


@sessions_router.patch("/{session_id}", response_model=FocusSessionDetail, summary="Змінити сесію")
def update_session(session_id: uuid.UUID, data: FocusSessionUpdate, user: CurrentUser, db: DbSession):
    return FocusSessionService(db).update(user.id, session_id, data)


@sessions_router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Видалити сесію")
def delete_session(session_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    FocusSessionService(db).delete(user.id, session_id)


@sessions_router.post(
    "/{session_id}/intervals",
    response_model=SessionIntervalRead,
    status_code=status.HTTP_201_CREATED,
    summary="Додати інтервал роботи до сесії",
)
def add_interval(session_id: uuid.UUID, data: SessionIntervalIn, user: CurrentUser, db: DbSession):
    return FocusSessionService(db).add_interval(user.id, session_id, data)


@plans_router.get("", response_model=Page[PlanSuggestionRead], summary="Пропозиції планів від мовної моделі")
def list_plans(user: CurrentUser, db: DbSession, page: Paging):
    items, total = PlanSuggestionService(db).list(user.id, page)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@plans_router.get("/{plan_id}", response_model=PlanSuggestionRead, summary="Отримати пропозицію плану")
def get_plan(plan_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return PlanSuggestionService(db).get(user.id, plan_id)
