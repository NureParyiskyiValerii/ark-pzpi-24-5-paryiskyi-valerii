"""Timer business logic: starting and controlling sessions, the conflict rule and cube events.

A user has at most one active session. Every state change goes through the pure state
machine (``app.domain.state_machine``) and maintains the running intervals:
pausing closes the open interval, resuming opens a new one, finishing closes it for good.

Conflict rule (physical priority). Commands may come from the cube and from client apps at
almost the same moment. Within ``conflict_window_seconds``:
* a client command on a session the cube has just changed is rejected (409 physical_priority);
* a late cube event older than a client change is still applied – the physical action wins.
Outside the window, a cube event older than the session's last change is ignored as stale.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.domain.state_machine import (
    FINAL_STATES,
    Action,
    InvalidTransitionError,
    next_state,
    outcome_of_switch,
    running_state,
)
from app.models import Device, DeviceEvent, FocusSession, Mode, User
from app.models.enums import DeviceType, EventType, ModeType, SessionSource, SessionState
from app.repositories import FocusSessionRepository, ModeRepository, SessionIntervalRepository, TaskRepository
from app.services.settings import SettingsService, SystemSettings


@dataclass(slots=True)
class EventOutcome:
    """How one device event was interpreted."""

    seq: int
    outcome: str
    session_id: uuid.UUID | None = None
    state: SessionState | None = None


class TimerService:
    def __init__(self, session: Session, settings: SystemSettings | None = None) -> None:
        self.session = session
        self.sessions = FocusSessionRepository(session)
        self.intervals = SessionIntervalRepository(session)
        self.settings = settings or SettingsService(session).current()

    # ------------------------------------------------------------------ queries
    def active(self, user_id: uuid.UUID) -> FocusSession | None:
        return self.sessions.get_active(user_id)

    def worked_seconds(self, focus: FocusSession, at: datetime) -> float:
        """Running time of a session up to ``at`` (pauses excluded)."""
        return sum(((i.ended_at or at) - i.started_at).total_seconds() for i in focus.intervals)

    # ------------------------------------------------------------------ user commands
    def start(
        self,
        user: User,
        mode_id: uuid.UUID,
        task_id: uuid.UUID | None = None,
        source: SessionSource = SessionSource.WEB,
        at: datetime | None = None,
        device_id: uuid.UUID | None = None,
        note: str | None = None,
    ) -> FocusSession:
        """Start a session; the previous active one is finished as completed or abandoned."""
        at = at or datetime.now(UTC)
        mode = ModeRepository(self.session).get_owned(mode_id, user.id)
        if mode is None:
            raise ValidationFailedError("invalid_reference", entity="mode")
        if task_id is not None and TaskRepository(self.session).get_owned(task_id, user.id) is None:
            raise ValidationFailedError("invalid_reference", entity="task")
        current = self.active(user.id)
        if current is not None:
            if source is not SessionSource.CUBE:
                self._check_physical_priority(current, at)
            self.finish_by_switch(current, at, source)
        focus = self._open(user.id, mode, task_id, source, at, device_id, note)
        self.session.commit()
        self.session.refresh(focus)
        return focus

    def command(
        self, user: User, session_id: uuid.UUID, action: Action, source: SessionSource = SessionSource.WEB
    ) -> FocusSession:
        """Pause / resume / complete / abandon from a client application (conflict rule applies)."""
        focus = self.sessions.get_owned(session_id, user.id)
        if focus is None:
            raise NotFoundError(entity="session")
        at = datetime.now(UTC)
        if source is not SessionSource.CUBE:
            self._check_physical_priority(focus, at)
        self.apply(focus, action, at, source)
        self.session.commit()
        self.session.refresh(focus)
        return focus

    # ------------------------------------------------------------------ state changes
    def apply(self, focus: FocusSession, action: Action, at: datetime, source: SessionSource) -> SessionState:
        """Move the session through the state machine and keep its intervals consistent."""
        mode_type = self._mode_type(focus)
        try:
            new_state = next_state(focus.state, action, mode_type)
        except InvalidTransitionError as exc:
            raise ConflictError("invalid_transition", action=action.value, state=focus.state.value) from exc
        at = max(at, focus.last_transition_at or focus.started_at)  # time never goes backwards
        if new_state is SessionState.PAUSED or new_state in FINAL_STATES:
            self._close_open_interval(focus, at)
        elif focus.state is SessionState.PAUSED:
            focus.intervals.append(self.intervals.model(started_at=at))
        if new_state in FINAL_STATES:
            focus.ended_at = at
        focus.state = new_state
        focus.last_transition_at = at
        focus.last_transition_source = source
        self.session.flush()
        return new_state

    def finish_by_switch(self, focus: FocusSession, at: datetime, source: SessionSource) -> SessionState:
        """End a session interrupted by another one: completed if enough of the plan was worked."""
        worked = self.worked_seconds(focus, at)
        final = outcome_of_switch(worked, focus.planned_duration_seconds, self.settings.completion_threshold)
        return self.apply(focus, Action.COMPLETE if final is SessionState.COMPLETED else Action.ABANDON, at, source)

    # ------------------------------------------------------------------ device events
    def interpret_events(self, device: Device, events: list[DeviceEvent]) -> list[EventOutcome]:
        """Apply newly stored events of one device in device order and record each outcome."""
        user = self.session.get(User, device.user_id) if device.user_id else None
        source = SessionSource.MOBILE if device.device_type is DeviceType.MOBILE else SessionSource.CUBE
        outcomes = []
        for event in events:
            if user is None:
                result = EventOutcome(event.seq, "unpaired")
            else:
                result = self._interpret(user, device, event, source)
            event.outcome = result.outcome
            if result.session_id is not None:
                event.session_id = result.session_id
            outcomes.append(result)
        self.session.flush()
        return outcomes

    def _interpret(self, user: User, device: Device, event: DeviceEvent, source: SessionSource) -> EventOutcome:
        at = event.corrected_time or event.device_time
        active = self.active(user.id)
        if active is not None and active.last_transition_at is not None and at < active.last_transition_at:
            lag = active.last_transition_at - at
            physical_wins = (
                source is SessionSource.CUBE
                and active.last_transition_source is not SessionSource.CUBE
                and lag <= timedelta(seconds=self.settings.conflict_window_seconds)
            )
            if not physical_wins:
                return EventOutcome(event.seq, "stale", active.id, active.state)
        if source is not SessionSource.CUBE and active is not None and self._cube_has_priority(active, at):
            return EventOutcome(event.seq, "conflict", active.id, active.state)
        try:
            return self._dispatch(user, device, event, source, active, at)
        except (ConflictError, ValidationFailedError):
            return EventOutcome(event.seq, "invalid", active.id if active else None, active.state if active else None)

    def _dispatch(
        self,
        user: User,
        device: Device,
        event: DeviceEvent,
        source: SessionSource,
        active: FocusSession | None,
        at: datetime,
    ) -> EventOutcome:
        kind = event.event_type
        if kind is EventType.FACE_CHANGED:
            return self._on_face_changed(user, device, event, source, active, at)
        if kind is EventType.SESSION_STARTED:
            mode_id = event.payload.get("mode_id")
            if mode_id is None:
                return EventOutcome(event.seq, "invalid")
            task_id = event.payload.get("task_id")
            focus = self._start_from_event(user, uuid.UUID(str(mode_id)), task_id, source, at, device)
            return EventOutcome(event.seq, "session_started", focus.id, focus.state)
        if active is None:
            return EventOutcome(event.seq, "no_session")
        action = {
            EventType.TAP: Action.TOGGLE,
            EventType.LONG_PRESS: Action.COMPLETE,
            EventType.TIMER_FINISHED: Action.TIMER_FINISHED,
            EventType.SESSION_PAUSED: Action.PAUSE,
            EventType.SESSION_RESUMED: Action.RESUME,
            EventType.SESSION_COMPLETED: Action.COMPLETE,
        }[kind]
        state = self.apply(active, action, at, source)
        return EventOutcome(event.seq, state.value, active.id, state)

    def _on_face_changed(
        self,
        user: User,
        device: Device,
        event: DeviceEvent,
        source: SessionSource,
        active: FocusSession | None,
        at: datetime,
    ) -> EventOutcome:
        """Turning the cube selects the mode assigned to the upper face."""
        face = event.payload.get("face")
        mapping = next((m for m in device.face_mappings if m.face_index == face), None)
        if mapping is None:
            return EventOutcome(event.seq, "unmapped_face", active.id if active else None)
        mode: Mode = mapping.mode
        if mode.mode_type is ModeType.IDLE:
            if active is None:
                return EventOutcome(event.seq, "idle")
            state = self.finish_by_switch(active, at, source)
            return EventOutcome(event.seq, "session_finished", active.id, state)
        if active is not None and active.mode_id == mode.id:
            if active.state is SessionState.PAUSED:
                state = self.apply(active, Action.RESUME, at, source)
                return EventOutcome(event.seq, state.value, active.id, state)
            return EventOutcome(event.seq, "unchanged", active.id, active.state)
        task_id = active.task_id if active is not None else None
        focus = self._start_from_event(user, mode.id, task_id, source, at, device)
        return EventOutcome(event.seq, "session_started", focus.id, focus.state)

    def _start_from_event(
        self,
        user: User,
        mode_id: uuid.UUID,
        task_id: uuid.UUID | str | None,
        source: SessionSource,
        at: datetime,
        device: Device,
    ) -> FocusSession:
        mode = ModeRepository(self.session).get_owned(mode_id, user.id)
        if mode is None:
            raise ValidationFailedError("invalid_reference", entity="mode")
        task = uuid.UUID(str(task_id)) if task_id else None
        if task is not None and TaskRepository(self.session).get_owned(task, user.id) is None:
            task = None
        current = self.active(user.id)
        if current is not None:
            self.finish_by_switch(current, at, source)
        return self._open(user.id, mode, task, source, at, device.id, None)

    # ------------------------------------------------------------------ helpers
    def _open(
        self,
        user_id: uuid.UUID,
        mode: Mode,
        task_id: uuid.UUID | None,
        source: SessionSource,
        at: datetime,
        device_id: uuid.UUID | None,
        note: str | None,
    ) -> FocusSession:
        focus = self.sessions.create(
            user_id=user_id,
            mode_id=mode.id,
            task_id=task_id,
            device_id=device_id,
            source=source,
            state=running_state(mode.mode_type),
            planned_duration_seconds=mode.duration_seconds,
            started_at=at,
            last_transition_at=at,
            last_transition_source=source,
            note=note,
        )
        self.intervals.create(session_id=focus.id, started_at=at)
        self.session.refresh(focus)
        return focus

    def _close_open_interval(self, focus: FocusSession, at: datetime) -> None:
        for interval in focus.intervals:
            if interval.ended_at is None:
                interval.ended_at = max(at, interval.started_at)

    def _mode_type(self, focus: FocusSession) -> ModeType:
        return self.session.get(Mode, focus.mode_id).mode_type

    def _cube_has_priority(self, focus: FocusSession, at: datetime) -> bool:
        if focus.last_transition_source is not SessionSource.CUBE or focus.last_transition_at is None:
            return False
        return at - focus.last_transition_at < timedelta(seconds=self.settings.conflict_window_seconds)

    def _check_physical_priority(self, focus: FocusSession, at: datetime) -> None:
        """Reject a client command if the cube changed this session moments ago."""
        if self._cube_has_priority(focus, at):
            window = timedelta(seconds=self.settings.conflict_window_seconds)
            left = window - (at - focus.last_transition_at)
            raise ConflictError("physical_priority", seconds=max(1, round(left.total_seconds())))
