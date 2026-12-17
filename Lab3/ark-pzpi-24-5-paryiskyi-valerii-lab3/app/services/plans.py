"""Period summary and plan proposal; the plan changes tasks only after the user accepts it."""

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationFailedError
from app.domain.planner import TaskInput, build_plan, daily_capacity
from app.models import PlanSuggestion, Task, User
from app.models.enums import ConsentType, PlanStatus, TaskStatus
from app.repositories import ConsentRepository, PlanSuggestionRepository
from app.schemas.common import PageParams
from app.services.llm import (
    LLMUnavailableError,
    OllamaSummaryGenerator,
    SummaryContext,
    SummaryGenerator,
    TemplateSummaryGenerator,
)
from app.services.settings import SettingsService
from app.services.stats import StatsService

MAX_PLAN_DAYS = 14


class PlanService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.plans = PlanSuggestionRepository(session)
        self.settings = SettingsService(session).current()

    # ------------------------------------------------------------------ read
    def list_for_user(self, user_id: uuid.UUID, page: PageParams) -> tuple[list[PlanSuggestion], int]:
        return self.plans.list(
            filters=[PlanSuggestion.user_id == user_id],
            order_by=[PlanSuggestion.created_at.desc()],
            limit=page.limit,
            offset=page.offset,
        )

    def get(self, user_id: uuid.UUID, plan_id: uuid.UUID) -> PlanSuggestion:
        plan = self.plans.get_owned(plan_id, user_id)
        if plan is None:
            raise NotFoundError(entity="plan")
        return plan

    # ------------------------------------------------------------------ generate
    def generate(self, user: User, period_start: date, period_end: date) -> PlanSuggestion:
        """Summarise the recent history and propose how to spread open tasks over the period."""
        if ConsentRepository(self.session).get_active(user.id, ConsentType.LLM_PROCESSING) is None:
            raise PermissionDeniedError("consent_required", consent=ConsentType.LLM_PROCESSING.value)
        if period_end < period_start or (period_end - period_start).days >= MAX_PLAN_DAYS:
            raise ValidationFailedError("invalid_period", detail=f"1–{MAX_PLAN_DAYS} days")

        stats_service = StatsService(self.session, self.settings)
        history = stats_service.history_daily_minutes(user, period_start)
        capacity = daily_capacity(history)
        tasks = self._open_tasks(user)
        spent = stats_service.spent_minutes_by_task(user, [t.id for t in tasks])
        inputs = [
            TaskInput(t.id, t.title, t.priority, t.due_date, t.estimated_minutes, spent.get(t.id, 0.0)) for t in tasks
        ]
        days = [period_start + timedelta(days=n) for n in range((period_end - period_start).days + 1)]
        plan = build_plan(inputs, days, capacity)

        days_back = self.settings.stats_history_days
        recent = stats_service.summary(user, period_start - timedelta(days=days_back), period_start - timedelta(days=1))
        context = SummaryContext(user.locale, recent, self._all_titles(user), plan)
        summary, model_name = self._summarise(context)
        suggestion = self.plans.create(
            user_id=user.id,
            period_start=period_start,
            period_end=period_end,
            summary=summary,
            plan=plan,
            status=PlanStatus.DRAFT,
            model_name=model_name,
        )
        self.session.commit()
        return suggestion

    def _summarise(self, context: SummaryContext) -> tuple[str, str]:
        """Ask the configured generator; fall back to the template if the model is unavailable."""
        generator: SummaryGenerator = TemplateSummaryGenerator()
        if self.settings.llm_provider == "ollama":
            generator = OllamaSummaryGenerator(get_settings().ollama_url, self.settings.llm_model)
        try:
            return generator.generate(context), generator.model_name
        except LLMUnavailableError:
            fallback = TemplateSummaryGenerator()
            return fallback.generate(context), f"{fallback.model_name} (fallback)"

    def _all_titles(self, user: User) -> dict[str, str]:
        """Titles of all the user's tasks – the summary may mention already finished ones."""
        rows = self.session.execute(select(Task.id, Task.title).where(Task.user_id == user.id))
        return {str(task_id): title for task_id, title in rows}

    def _open_tasks(self, user: User) -> list[Task]:
        stmt = select(Task).where(Task.user_id == user.id, Task.status.in_([TaskStatus.TODO, TaskStatus.IN_PROGRESS]))
        return list(self.session.scalars(stmt))

    # ------------------------------------------------------------------ decision
    def accept(self, user: User, plan_id: uuid.UUID) -> PlanSuggestion:
        """Apply the plan: a task without a due date gets the last day it is scheduled for."""
        plan = self._draft(user, plan_id, "accept")
        last_day: dict[str, date] = {}
        for day in plan.plan.get("days", []):
            for item in day["items"]:
                last_day[item["task_id"]] = date.fromisoformat(day["date"])
        for task_id, day in last_day.items():
            task = self.session.get(Task, uuid.UUID(task_id))
            if task is not None and task.user_id == user.id and task.due_date is None:
                task.due_date = day
        return self._decide(plan, PlanStatus.ACCEPTED)

    def reject(self, user: User, plan_id: uuid.UUID) -> PlanSuggestion:
        return self._decide(self._draft(user, plan_id, "reject"), PlanStatus.REJECTED)

    def _draft(self, user: User, plan_id: uuid.UUID, action: str) -> PlanSuggestion:
        plan = self.get(user.id, plan_id)
        if plan.status is not PlanStatus.DRAFT:
            raise ConflictError("invalid_transition", action=action, state=plan.status.value)
        return plan

    def _decide(self, plan: PlanSuggestion, status: PlanStatus) -> PlanSuggestion:
        plan.status = status
        plan.decided_at = datetime.now(UTC)
        self.session.commit()
        self.session.refresh(plan)
        return plan
