"""Unit tests of the pure business rules (no database)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.domain.clock import ClockSample, estimate_offset
from app.domain.intervals import Interval, longest_streak, merge, overlap_seconds, split_by_local_day, total_seconds
from app.domain.planner import TaskInput, build_plan, daily_capacity, remaining_minutes
from app.domain.state_machine import Action, InvalidTransitionError, next_state, outcome_of_switch
from app.domain.stats import SessionFacts, compute_stats
from app.models.enums import ModeType, SessionState

T0 = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)
KYIV = ZoneInfo("Europe/Kyiv")


def span(start_min: int, end_min: int) -> Interval:
    return Interval(T0 + timedelta(minutes=start_min), T0 + timedelta(minutes=end_min))


def test_merge_unions_overlapping_and_touching_intervals():
    merged = merge([span(30, 50), span(0, 20), span(10, 25), span(50, 60)])
    assert merged == [span(0, 25), span(30, 60)]
    assert total_seconds([span(0, 20), span(10, 30)]) == 30 * 60
    assert overlap_seconds([span(0, 20), span(10, 30)]) == 10 * 60


def test_split_by_local_day_cuts_at_local_midnight():
    # 21:30–22:30 UTC on 14 Dec is 23:30–00:30 in Kyiv (UTC+2): half an hour on each local day
    start = datetime(2026, 12, 14, 21, 30, tzinfo=UTC)
    days = split_by_local_day([Interval(start, start + timedelta(hours=1))], KYIV)
    assert days == {date(2026, 12, 14): 1800, date(2026, 12, 15): 1800}


def test_longest_streak():
    assert longest_streak([date(2026, 12, d) for d in (1, 2, 3, 5, 6)]) == 3
    assert longest_streak([]) == 0


@pytest.mark.parametrize(
    ("state", "action", "mode", "expected"),
    [
        (SessionState.RUNNING, Action.PAUSE, ModeType.WORK, SessionState.PAUSED),
        (SessionState.PAUSED, Action.RESUME, ModeType.WORK, SessionState.RUNNING),
        (SessionState.PAUSED, Action.TOGGLE, ModeType.SHORT_BREAK, SessionState.ON_BREAK),
        (SessionState.ON_BREAK, Action.TOGGLE, ModeType.SHORT_BREAK, SessionState.PAUSED),
        (SessionState.RUNNING, Action.TIMER_FINISHED, ModeType.WORK, SessionState.COMPLETED),
        (SessionState.PAUSED, Action.ABANDON, ModeType.WORK, SessionState.ABANDONED),
    ],
)
def test_state_machine_transitions(state, action, mode, expected):
    assert next_state(state, action, mode) is expected


@pytest.mark.parametrize(
    ("state", "action"),
    [
        (SessionState.COMPLETED, Action.RESUME),
        (SessionState.RUNNING, Action.RESUME),
        (SessionState.PAUSED, Action.PAUSE),
    ],
)
def test_state_machine_rejects_invalid_transitions(state, action):
    with pytest.raises(InvalidTransitionError):
        next_state(state, action, ModeType.WORK)


def test_outcome_of_switch_uses_threshold():
    assert outcome_of_switch(23 * 60, 25 * 60, 0.9) is SessionState.COMPLETED
    assert outcome_of_switch(10 * 60, 25 * 60, 0.9) is SessionState.ABANDONED
    assert outcome_of_switch(10, 0, 0.9) is SessionState.COMPLETED


def test_clock_offset_prefers_low_delay_samples():
    def sample(offset_ms: int, delay_ms: int) -> ClockSample:
        t0 = T0
        t1 = t0 + timedelta(milliseconds=offset_ms + delay_ms / 2)
        t2 = t1 + timedelta(milliseconds=5)
        t3 = t2 - timedelta(milliseconds=offset_ms) + timedelta(milliseconds=delay_ms / 2)
        return ClockSample(t0, t1, t2, t3)

    samples = [sample(1500, 40), sample(1520, 60), sample(1490, 50), sample(4000, 900)]
    estimate = estimate_offset(samples)
    assert estimate.samples_used == 2
    assert 1490 <= estimate.offset_ms <= 1500
    assert estimate.delay_ms == 40
    with pytest.raises(ValueError):
        estimate_offset([])


def test_stats_do_not_double_count_overlapping_sessions():
    task = uuid.uuid4()
    facts = [
        SessionFacts(uuid.uuid4(), task, ModeType.WORK, SessionState.COMPLETED, [span(0, 25)]),
        SessionFacts(uuid.uuid4(), task, ModeType.WORK, SessionState.ABANDONED, [span(10, 20), span(30, 40)]),
        SessionFacts(uuid.uuid4(), None, ModeType.SHORT_BREAK, SessionState.COMPLETED, [span(25, 30)]),
    ]
    stats = compute_stats(facts, date(2026, 12, 14), date(2026, 12, 14), KYIV, streak_min_seconds=60)
    assert stats.focus_seconds == 35 * 60  # union of 0–25 and 30–40
    assert stats.naive_focus_seconds == 45 * 60
    assert stats.overlap_seconds == 10 * 60
    assert stats.break_seconds == 5 * 60
    assert stats.completion_rate == 0.667
    assert stats.pauses_total == 1
    assert stats.focus_by_task == [(task, 35 * 60)]


def test_planner_capacity_and_edf_order():
    assert daily_capacity([]) == 120
    assert daily_capacity([0, 30, 200, 210, 500]) == 200  # median 205 → 8 blocks
    urgent = TaskInput(uuid.uuid4(), "Urgent", 3, date(2026, 12, 16), 100, 0)
    important = TaskInput(uuid.uuid4(), "Important", 1, None, None, 0)
    assert remaining_minutes(TaskInput(uuid.uuid4(), "x", 2, None, 60, 50)) == 25
    plan = build_plan([important, urgent], [date(2026, 12, 15), date(2026, 12, 16)], capacity=75)
    first_day = plan["days"][0]["items"]
    assert first_day[0]["title"] == "Urgent"  # earliest deadline goes first
    assert plan["days"][0]["total_minutes"] == 75
    assert [i["title"] for i in plan["days"][1]["items"]] == ["Urgent", "Important"]
    assert plan["unscheduled"] == []
    assert plan["at_risk"] == []
    tight = build_plan([urgent], [date(2026, 12, 17)], capacity=50)
    assert tight["at_risk"] == [str(urgent.task_id)]  # cannot finish before 16 Dec
