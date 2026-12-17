"""Focus statistics over a period: totals without double counting, per day, per task.

Input is a list of ``SessionFacts`` (already loaded from the database); the computation is
pure, so it is covered by unit tests independently of PostgreSQL.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import fmean, median, pstdev
from zoneinfo import ZoneInfo

from app.domain.intervals import Interval, clip, local_day_bounds, longest_streak, merge, split_by_local_day
from app.domain.state_machine import BREAK_MODES, FOCUS_MODES
from app.models.enums import ModeType, SessionState


@dataclass(slots=True)
class SessionFacts:
    """What the statistics need to know about one session."""

    session_id: uuid.UUID
    task_id: uuid.UUID | None
    mode_type: ModeType
    state: SessionState
    intervals: list[Interval]


@dataclass(slots=True)
class FocusStats:
    period_start: date
    period_end: date
    focus_seconds: int
    break_seconds: int
    naive_focus_seconds: int
    overlap_seconds: int
    sessions_total: int
    sessions_completed: int
    sessions_abandoned: int
    completion_rate: float
    pauses_total: int
    break_ratio: float
    daily_mean_seconds: int
    daily_median_seconds: int
    daily_stdev_seconds: int
    longest_streak_days: int
    focus_by_day: list[tuple[date, int]] = field(default_factory=list)
    focus_by_task: list[tuple[uuid.UUID | None, int]] = field(default_factory=list)


def compute_stats(
    sessions: list[SessionFacts],
    period_start: date,
    period_end: date,
    tz: ZoneInfo,
    streak_min_seconds: int,
) -> FocusStats:
    """Aggregate sessions of the local-date period ``[period_start, period_end]`` (inclusive)."""
    window_start, _ = local_day_bounds(period_start, tz)
    _, window_end = local_day_bounds(period_end, tz)

    focus: list[Interval] = []
    breaks: list[Interval] = []
    per_task: dict[uuid.UUID | None, list[Interval]] = defaultdict(list)
    finished = [s for s in sessions if s.state in (SessionState.COMPLETED, SessionState.ABANDONED)]
    pauses = 0
    for item in sessions:
        parts = clip(item.intervals, window_start, window_end)
        pauses += max(0, len(item.intervals) - 1)
        if item.mode_type in FOCUS_MODES:
            focus.extend(parts)
            per_task[item.task_id].extend(parts)
        elif item.mode_type in BREAK_MODES:
            breaks.extend(parts)

    focus_union = merge(focus)
    focus_seconds = sum(i.seconds for i in focus_union)
    naive_seconds = sum(i.seconds for i in focus)
    break_seconds = sum(i.seconds for i in merge(breaks))

    by_day = split_by_local_day(focus_union, tz)
    days = [period_start + timedelta(days=n) for n in range((period_end - period_start).days + 1)]
    daily = [by_day.get(d, 0.0) for d in days]
    completed = sum(1 for s in finished if s.state is SessionState.COMPLETED)

    return FocusStats(
        period_start=period_start,
        period_end=period_end,
        focus_seconds=round(focus_seconds),
        break_seconds=round(break_seconds),
        naive_focus_seconds=round(naive_seconds),
        overlap_seconds=round(naive_seconds - focus_seconds),
        sessions_total=len(sessions),
        sessions_completed=completed,
        sessions_abandoned=len(finished) - completed,
        completion_rate=round(completed / len(finished), 3) if finished else 0.0,
        pauses_total=pauses,
        break_ratio=round(break_seconds / focus_seconds, 3) if focus_seconds else 0.0,
        daily_mean_seconds=round(fmean(daily)) if daily else 0,
        daily_median_seconds=round(median(daily)) if daily else 0,
        daily_stdev_seconds=round(pstdev(daily)) if len(daily) > 1 else 0,
        longest_streak_days=longest_streak(d for d, secs in by_day.items() if secs >= streak_min_seconds),
        focus_by_day=[(d, round(by_day.get(d, 0.0))) for d in days],
        focus_by_task=sorted(
            ((task, round(sum(i.seconds for i in merge(parts)))) for task, parts in per_task.items()),
            key=lambda pair: pair[1],
            reverse=True,
        ),
    )


def session_intervals(raw: list[tuple[datetime, datetime | None]], now: datetime) -> list[Interval]:
    """Turn stored intervals into ``Interval`` objects; an open interval lasts until ``now``."""
    return [Interval(start, end or now) for start, end in raw if (end or now) >= start]
