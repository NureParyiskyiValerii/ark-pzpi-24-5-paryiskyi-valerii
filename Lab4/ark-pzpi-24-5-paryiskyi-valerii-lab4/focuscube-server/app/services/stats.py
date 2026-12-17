"""Loads sessions of a user and feeds them to the pure statistics and planning methods."""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailedError
from app.domain.intervals import Interval, local_day_bounds, merge
from app.domain.stats import FocusStats, SessionFacts, compute_stats, session_intervals
from app.models import FocusSession, Mode, User
from app.repositories import FocusSessionRepository
from app.services.settings import SettingsService, SystemSettings

MAX_PERIOD_DAYS = 366


def user_zone(user: User) -> ZoneInfo:
    """The user's time zone; an unknown name falls back to UTC instead of failing the request."""
    try:
        return ZoneInfo(user.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


class StatsService:
    def __init__(self, session: Session, settings: SystemSettings | None = None) -> None:
        self.session = session
        self.settings = settings or SettingsService(session).current()

    def today(self, user: User) -> date:
        return datetime.now(user_zone(user)).date()

    def summary(self, user: User, date_from: date | None = None, date_to: date | None = None) -> FocusStats:
        """Statistics of a local-date period; by default the last seven days including today."""
        date_to = date_to or self.today(user)
        date_from = date_from or date_to - timedelta(days=6)
        if date_from > date_to:
            raise ValidationFailedError("invalid_period", detail="date_from > date_to")
        if (date_to - date_from).days >= MAX_PERIOD_DAYS:
            raise ValidationFailedError("invalid_period", detail=f"max {MAX_PERIOD_DAYS} days")
        tz = user_zone(user)
        facts = self.load_facts(user, date_from, date_to, tz)
        return compute_stats(facts, date_from, date_to, tz, self.settings.streak_min_focus_minutes * 60)

    def load_facts(self, user: User, date_from: date, date_to: date, tz: ZoneInfo) -> list[SessionFacts]:
        start, _ = local_day_bounds(date_from, tz)
        _, end = local_day_bounds(date_to, tz)
        sessions = FocusSessionRepository(self.session).in_window(user.id, start, end)
        mode_types = self._mode_types(user.id)
        now = datetime.now(UTC)
        return [
            SessionFacts(
                session_id=s.id,
                task_id=s.task_id,
                mode_type=mode_types[s.mode_id],
                state=s.state,
                intervals=session_intervals([(i.started_at, i.ended_at) for i in s.intervals], now),
            )
            for s in sessions
        ]

    def history_daily_minutes(self, user: User, before: date) -> list[float]:
        """Focus minutes per day for the ``stats_history_days`` days preceding ``before``."""
        days = self.settings.stats_history_days
        stats = self.summary(user, before - timedelta(days=days), before - timedelta(days=1))
        return [seconds / 60 for _, seconds in stats.focus_by_day]

    def spent_minutes_by_task(self, user: User, task_ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
        """All-time focus per task, overlaps counted once."""
        if not task_ids:
            return {}
        stmt = select(FocusSession).where(FocusSession.user_id == user.id, FocusSession.task_id.in_(task_ids))
        now = datetime.now(UTC)
        parts: dict[uuid.UUID, list[Interval]] = defaultdict(list)
        for focus in self.session.scalars(stmt):
            parts[focus.task_id].extend(session_intervals([(i.started_at, i.ended_at) for i in focus.intervals], now))
        return {task: sum(i.seconds for i in merge(items)) / 60 for task, items in parts.items()}

    def _mode_types(self, user_id: uuid.UUID) -> dict:
        return dict(self.session.execute(select(Mode.id, Mode.mode_type).where(Mode.user_id == user_id)).all())
