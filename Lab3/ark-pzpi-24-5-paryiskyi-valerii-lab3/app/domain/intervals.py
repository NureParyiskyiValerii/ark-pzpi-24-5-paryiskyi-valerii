"""Time-interval arithmetic: union by a sweep line, clipping and splitting by local days.

Focus time must not be counted twice when sessions overlap (for example, a session on the
cube and a forgotten one in the mobile app). The union of intervals is computed with the
classic sweep-line algorithm in O(n log n): sort by start, then merge while scanning.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True, slots=True)
class Interval:
    """A half-open time span ``[start, end)`` with timezone-aware bounds."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("interval end must not be earlier than its start")

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()


def merge(intervals: Iterable[Interval]) -> list[Interval]:
    """Return the union of intervals as a sorted list of disjoint intervals (sweep line).

    Touching intervals (``a.end == b.start``) are merged as well.
    """
    ordered = sorted((i for i in intervals if i.end > i.start), key=lambda i: i.start)
    merged: list[Interval] = []
    for current in ordered:
        if merged and current.start <= merged[-1].end:
            last = merged[-1]
            if current.end > last.end:
                merged[-1] = Interval(last.start, current.end)
        else:
            merged.append(current)
    return merged


def total_seconds(intervals: Iterable[Interval]) -> float:
    """Length of the union of intervals, i.e. without double counting overlaps."""
    return sum(i.seconds for i in merge(intervals))


def overlap_seconds(intervals: Iterable[Interval]) -> float:
    """How much time is counted more than once when the plain lengths are summed."""
    items = list(intervals)
    return sum(i.seconds for i in items) - total_seconds(items)


def clip(intervals: Iterable[Interval], start: datetime, end: datetime) -> list[Interval]:
    """Cut every interval to the window ``[start, end)`` and drop the empty ones."""
    clipped = []
    for item in intervals:
        lo, hi = max(item.start, start), min(item.end, end)
        if hi > lo:
            clipped.append(Interval(lo, hi))
    return clipped


def local_day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """UTC-comparable bounds of a calendar day in the user's time zone (DST-safe)."""
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
    return start, end


def split_by_local_day(intervals: Iterable[Interval], tz: ZoneInfo) -> dict[date, float]:
    """Seconds of the union per local calendar day; an interval crossing midnight is split."""
    result: dict[date, float] = {}
    for item in merge(intervals):
        day = item.start.astimezone(tz).date()
        last_day = item.end.astimezone(tz).date()
        while day <= last_day:
            lo, hi = local_day_bounds(day, tz)
            part = min(item.end, hi) - max(item.start, lo)
            if part.total_seconds() > 0:
                result[day] = result.get(day, 0.0) + part.total_seconds()
            day += timedelta(days=1)
    return result


def longest_streak(days: Iterable[date]) -> int:
    """Length of the longest run of consecutive calendar days."""
    ordered = sorted(set(days))
    best = run = 0
    previous: date | None = None
    for day in ordered:
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    return best
