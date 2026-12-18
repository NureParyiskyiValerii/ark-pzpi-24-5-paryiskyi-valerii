"""Plan proposal: distribute the remaining work of open tasks over the days of a period.

1. Daily capacity is the median of the user's non-zero daily focus over the history window,
   clamped to [60, 360] minutes (120 minutes when there is no history yet). The median is
   used instead of the mean so that one exceptional day does not inflate the plan.
2. Remaining work of a task is its estimate minus the focus already spent on it, rounded up
   to whole focus blocks (25 minutes); tasks without an estimate get two blocks.
3. Tasks are ordered by Earliest Deadline First, then by priority (1 – highest); the greedy
   algorithm fills each day up to the capacity, splitting a task across days if needed.
4. A task whose last block lands after its due date is reported as "at risk".
"""

import math
import uuid
from dataclasses import dataclass
from datetime import date
from statistics import median
from typing import Any

BLOCK_MINUTES = 25
DEFAULT_BLOCKS = 2
MIN_CAPACITY, MAX_CAPACITY, DEFAULT_CAPACITY = 60, 360, 120


@dataclass(frozen=True, slots=True)
class TaskInput:
    task_id: uuid.UUID
    title: str
    priority: int
    due_date: date | None
    estimated_minutes: int | None
    spent_minutes: float


def daily_capacity(history_daily_minutes: list[float]) -> int:
    """Typical focus minutes per day, rounded down to whole blocks."""
    worked = [m for m in history_daily_minutes if m > 0]
    if not worked:
        return DEFAULT_CAPACITY
    capped = min(max(median(worked), MIN_CAPACITY), MAX_CAPACITY)
    return int(capped // BLOCK_MINUTES) * BLOCK_MINUTES


def remaining_minutes(task: TaskInput) -> int:
    """Work left on a task in whole focus blocks (at least one block)."""
    if task.estimated_minutes is None:
        return DEFAULT_BLOCKS * BLOCK_MINUTES
    left = max(task.estimated_minutes - task.spent_minutes, BLOCK_MINUTES)
    return math.ceil(left / BLOCK_MINUTES) * BLOCK_MINUTES


def build_plan(tasks: list[TaskInput], days: list[date], capacity: int) -> dict[str, Any]:
    """Greedy EDF scheduling of task blocks into days; returns a JSON-ready plan."""
    queue = sorted(tasks, key=lambda t: (t.due_date or date.max, t.priority, t.title))
    left = {t.task_id: remaining_minutes(t) for t in queue}
    finish_day: dict[uuid.UUID, date] = {}
    plan_days = []
    for day in days:
        free = capacity
        items = []
        for task in queue:
            if free < BLOCK_MINUTES:
                break
            if left[task.task_id] == 0:
                continue
            minutes = min(left[task.task_id], free // BLOCK_MINUTES * BLOCK_MINUTES)
            left[task.task_id] -= minutes
            free -= minutes
            items.append({"task_id": str(task.task_id), "title": task.title, "minutes": minutes})
            if left[task.task_id] == 0:
                finish_day[task.task_id] = day
        plan_days.append({"date": day.isoformat(), "items": items, "total_minutes": capacity - free})

    unscheduled = [
        {"task_id": str(t.task_id), "title": t.title, "minutes": left[t.task_id]} for t in queue if left[t.task_id]
    ]
    at_risk = [
        str(t.task_id)
        for t in queue
        if t.due_date is not None and (left[t.task_id] > 0 or finish_day.get(t.task_id, date.min) > t.due_date)
    ]
    return {
        "capacity_minutes": capacity,
        "block_minutes": BLOCK_MINUTES,
        "days": plan_days,
        "unscheduled": unscheduled,
        "at_risk": at_risk,
    }
