"""Finite-state machine of a focus session.

States (``SessionState``)::

    (no active session) --start--> RUNNING | ON_BREAK        (break modes start ON_BREAK)
    RUNNING / ON_BREAK  --pause-->  PAUSED
    PAUSED              --resume--> RUNNING | ON_BREAK       (back to the state of the mode)
    any active state    --complete / timer_finished--> COMPLETED
    any active state    --abandon--> ABANDONED
    any active state    --switch--> COMPLETED or ABANDONED   (by the share of the planned time)

COMPLETED and ABANDONED are final. An invalid action raises ``InvalidTransitionError``.
"""

from enum import StrEnum

from app.models.enums import ModeType, SessionState

ACTIVE_STATES = frozenset({SessionState.RUNNING, SessionState.ON_BREAK, SessionState.PAUSED})
FINAL_STATES = frozenset({SessionState.COMPLETED, SessionState.ABANDONED})
BREAK_MODES = frozenset({ModeType.SHORT_BREAK, ModeType.LONG_BREAK})
FOCUS_MODES = frozenset({ModeType.WORK, ModeType.STUDY, ModeType.MEETING})


class Action(StrEnum):
    """Commands that change a session, coming from the cube or from a client application."""

    PAUSE = "pause"
    RESUME = "resume"
    TOGGLE = "toggle"
    COMPLETE = "complete"
    ABANDON = "abandon"
    TIMER_FINISHED = "timer_finished"


class InvalidTransitionError(Exception):
    """The action is not allowed in the current state."""

    def __init__(self, state: SessionState, action: Action) -> None:
        super().__init__(f"{action} is not allowed in state {state}")
        self.state = state
        self.action = action


def running_state(mode_type: ModeType) -> SessionState:
    """State of a session that is ticking: breaks are tracked separately from focus."""
    return SessionState.ON_BREAK if mode_type in BREAK_MODES else SessionState.RUNNING


def next_state(state: SessionState, action: Action, mode_type: ModeType) -> SessionState:
    """Pure transition function of the state machine."""
    if state in FINAL_STATES:
        raise InvalidTransitionError(state, action)
    if action is Action.TOGGLE:
        action = Action.RESUME if state is SessionState.PAUSED else Action.PAUSE
    if action is Action.PAUSE:
        if state is SessionState.PAUSED:
            raise InvalidTransitionError(state, action)
        return SessionState.PAUSED
    if action is Action.RESUME:
        if state is not SessionState.PAUSED:
            raise InvalidTransitionError(state, action)
        return running_state(mode_type)
    if action in (Action.COMPLETE, Action.TIMER_FINISHED):
        return SessionState.COMPLETED
    return SessionState.ABANDONED


def outcome_of_switch(worked_seconds: float, planned_seconds: int, threshold: float) -> SessionState:
    """Final state of a session that was interrupted by starting another one.

    The session counts as completed when at least ``threshold`` (e.g. 0.9) of the planned
    time was actually worked; open-ended sessions (planned 0) are always completed.
    """
    if planned_seconds <= 0 or worked_seconds >= threshold * planned_seconds:
        return SessionState.COMPLETED
    return SessionState.ABANDONED
