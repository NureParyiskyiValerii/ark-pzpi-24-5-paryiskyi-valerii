"""Endpoints: focus sessions and timer control, statistics, plan suggestions."""

import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import CurrentUser, DbSession
from app.domain.state_machine import Action
from app.models.enums import SessionSource
from app.schemas.common import Page, PageParams, page_params
from app.schemas.focus import (
    DayFocus,
    FocusSessionCreate,
    FocusSessionDetail,
    FocusSessionRead,
    FocusSessionUpdate,
    FocusStatsRead,
    PlanGenerateRequest,
    PlanSuggestionRead,
    SessionIntervalIn,
    SessionIntervalRead,
    SessionStart,
    TaskFocus,
    TimerCommand,
)
from app.services.focus import FocusSessionService
from app.services.plans import PlanService
from app.services.stats import StatsService
from app.services.timer import TimerService

sessions_router = APIRouter(prefix="/sessions", tags=["Фокус-сесії"])
plans_router = APIRouter(prefix="/plans", tags=["Підсумки та плани"])
stats_router = APIRouter(prefix="/stats", tags=["Статистика"])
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


@sessions_router.get("/active", response_model=FocusSessionDetail | None, summary="Поточна активна сесія")
def active_session(user: CurrentUser, db: DbSession):
    return TimerService(db).active(user.id)


@sessions_router.post(
    "/start",
    response_model=FocusSessionDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Запустити таймер (попередню активну сесію буде завершено)",
)
def start_session(data: SessionStart, user: CurrentUser, db: DbSession, source: SessionSource = SessionSource.WEB):
    return TimerService(db).start(user, data.mode_id, data.task_id, source=source, note=data.note)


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


# Declared after "/{session_id}/intervals" so that the literal path keeps priority.
@sessions_router.post(
    "/{session_id}/{command}", response_model=FocusSessionDetail, summary="Пауза, продовження або завершення сесії"
)
def control_session(
    session_id: uuid.UUID,
    command: TimerCommand,
    user: CurrentUser,
    db: DbSession,
    source: SessionSource = SessionSource.WEB,
):
    """Команда з клієнта; якщо сесію щойно змінено на кубику, діє правило пріоритету фізичної дії (409)."""
    return TimerService(db).command(user, session_id, Action(command.value), source)


@plans_router.get("", response_model=Page[PlanSuggestionRead], summary="Пропозиції планів від мовної моделі")
def list_plans(user: CurrentUser, db: DbSession, page: Paging):
    items, total = PlanService(db).list_for_user(user.id, page)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@plans_router.post(
    "/generate",
    response_model=PlanSuggestionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Сформувати підсумок і пропозицію плану (потрібна згода llm_processing)",
)
def generate_plan(data: PlanGenerateRequest, user: CurrentUser, db: DbSession):
    return PlanService(db).generate(user, data.period_start, data.period_end)


@plans_router.get("/{plan_id}", response_model=PlanSuggestionRead, summary="Отримати пропозицію плану")
def get_plan(plan_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return PlanService(db).get(user.id, plan_id)


@plans_router.post("/{plan_id}/accept", response_model=PlanSuggestionRead, summary="Підтвердити й застосувати план")
def accept_plan(plan_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return PlanService(db).accept(user, plan_id)


@plans_router.post("/{plan_id}/reject", response_model=PlanSuggestionRead, summary="Відхилити план")
def reject_plan(plan_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return PlanService(db).reject(user, plan_id)


@stats_router.get("/summary", response_model=FocusStatsRead, summary="Статистика фокусу за період")
def stats_summary(user: CurrentUser, db: DbSession, date_from: date | None = None, date_to: date | None = None):
    """Дні рахуються в часовому поясі користувача; за замовчуванням – останні 7 днів."""
    stats = StatsService(db).summary(user, date_from, date_to)
    titles = FocusSessionService(db).task_titles(user.id, [t for t, _ in stats.focus_by_task if t])
    return FocusStatsRead(
        **{k: getattr(stats, k) for k in FocusStatsRead.model_fields if k not in ("focus_by_day", "focus_by_task")},
        focus_by_day=[DayFocus(date=d, focus_seconds=sec) for d, sec in stats.focus_by_day],
        focus_by_task=[TaskFocus(task_id=t, title=titles.get(t), focus_seconds=sec) for t, sec in stats.focus_by_task],
    )
