"""Fill the database with demo data for manual testing and the video demonstration.

Usage:  python -m scripts.seed
Creates an administrator and a demo user with projects, open tasks, a paired cube with
configured faces (device token ``demo-cube-token``) and two weeks of focus history,
including sessions on the cube and in the mobile app that overlap in time.
Running it twice is safe (existing users are skipped). The history is deterministic.
"""

import random
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.security import sha256_hex
from app.db.session import SessionLocal
from app.models import FaceMapping, SessionInterval
from app.models.enums import DeviceStatus, DeviceType, SessionSource, SessionState, TaskStatus, UserRole
from app.repositories import (
    DeviceRepository,
    FocusSessionRepository,
    ModeRepository,
    ProjectRepository,
    TaskRepository,
    UserRepository,
)
from app.schemas.user import UserRegister
from app.services.users import AuthService

ADMIN = ("admin@example.com", "AdminPass123")
DEMO = ("valera@example.com", "DemoPass123")
DEMO_CUBE_TOKEN = "demo-cube-token"
HISTORY_DAYS = 14
SKIPPED_DAYS = {4, 10}  # days ago without any focus – they break the streak
OVERLAP_DAYS = {2, 6}  # days ago when a forgotten mobile session overlaps a cube session
KYIV = ZoneInfo("Europe/Kyiv")


def ensure_user(db, email: str, password: str, name: str):
    existing = UserRepository(db).get_by_email(email)
    if existing:
        return existing, False
    return AuthService(db).register(UserRegister(email=email, password=password, display_name=name)), True


def add_session(db, user_id, mode, start: datetime, minutes: int, *, task=None, device=None, pause=0, source=None):
    """A finished session; ``pause`` minutes in the middle split it into two intervals."""
    end = start + timedelta(minutes=minutes + pause)
    worked = minutes
    state = SessionState.COMPLETED if worked >= 0.9 * mode.duration_seconds / 60 else SessionState.ABANDONED
    source = source or (SessionSource.CUBE if device else SessionSource.WEB)
    session = FocusSessionRepository(db).create(
        user_id=user_id,
        task_id=task.id if task else None,
        mode_id=mode.id,
        device_id=device.id if device else None,
        source=source,
        state=state,
        planned_duration_seconds=mode.duration_seconds,
        started_at=start,
        ended_at=end,
        last_transition_at=end,
        last_transition_source=source,
    )
    if pause:
        half = start + timedelta(minutes=minutes // 2)
        db.add(SessionInterval(session_id=session.id, started_at=start, ended_at=half))
        db.add(SessionInterval(session_id=session.id, started_at=half + timedelta(minutes=pause), ended_at=end))
    else:
        db.add(SessionInterval(session_id=session.id, started_at=start, ended_at=end))
    return end


def seed_history(db, user, modes, tasks, cube, today: date) -> int:
    rng = random.Random(42)
    count = 0
    for days_ago in range(HISTORY_DAYS, 0, -1):
        if days_ago in SKIPPED_DAYS:
            continue
        day = today - timedelta(days=days_ago)
        moment = datetime.combine(day, time(10, rng.choice((0, 15, 30))), tzinfo=KYIV).astimezone(UTC)
        for block in range(rng.randint(2, 5)):
            task = tasks[block % len(tasks)]
            abandoned = rng.random() < 0.15
            work_minutes = 10 if abandoned else 25
            pause = 3 if rng.random() < 0.3 else 0
            start = moment
            moment = add_session(db, user.id, modes["work"], start, work_minutes, task=task, device=cube, pause=pause)
            if days_ago in OVERLAP_DAYS and block == 0:
                add_session(
                    db,
                    user.id,
                    modes["work"],
                    start + timedelta(minutes=15),
                    25,
                    task=task,
                    source=SessionSource.MOBILE,
                )
                count += 1
            rest = modes["long_break"] if block == 3 else modes["short_break"]
            moment = add_session(db, user.id, rest, moment, rest.duration_seconds // 60, device=cube)
            count += 2
    return count


def seed() -> None:
    db = SessionLocal()
    try:
        admin, _ = ensure_user(db, *ADMIN, "Administrator")
        admin.role = UserRole.ADMIN
        db.commit()

        user, created = ensure_user(db, *DEMO, "Valerii")
        if not created:
            print("Demo data already present.")
            return

        today = datetime.now(KYIV).date()
        projects = ProjectRepository(db)
        study = projects.create(user_id=user.id, name="University", color="#1E88E5")
        work = projects.create(user_id=user.id, name="Freelance", color="#43A047")
        repo = TaskRepository(db)
        lab2 = repo.create(
            user_id=user.id,
            project_id=study.id,
            title="Lab 2: database and API",
            priority=1,
            status=TaskStatus.DONE,
            estimated_minutes=300,
        )
        lab3 = repo.create(
            user_id=user.id,
            project_id=study.id,
            title="Lab 3: business logic",
            priority=1,
            status=TaskStatus.IN_PROGRESS,
            estimated_minutes=300,
            due_date=today + timedelta(days=3),
        )
        repo.create(user_id=user.id, project_id=study.id, title="Seminar 2 talk", priority=2, estimated_minutes=90)
        bot = repo.create(
            user_id=user.id,
            project_id=work.id,
            title="Telegram bot: fixes",
            priority=2,
            estimated_minutes=150,
            due_date=today + timedelta(days=6),
        )
        repo.create(user_id=user.id, project_id=study.id, title="Read the UML chapter", priority=3)

        modes = {
            m.mode_type.value: m
            for m in ModeRepository(db).list(filters=[ModeRepository.model.user_id == user.id], limit=10)[0]
        }
        cube = DeviceRepository(db).create(
            user_id=user.id,
            hardware_id="24:6F:28:AA:10:01",
            device_type=DeviceType.CUBE,
            name="FocusCube (demo history)",
            firmware_version="0.2.0",
            status=DeviceStatus.ACTIVE,
            token_hash=sha256_hex(DEMO_CUBE_TOKEN),
            last_seen_at=datetime.now(UTC),
        )
        order = ["work", "short_break", "long_break", "meeting", "study", "idle"]
        db.add_all(FaceMapping(device_id=cube.id, face_index=i + 1, mode_id=modes[t].id) for i, t in enumerate(order))

        sessions = seed_history(db, user, modes, [lab2, lab3, bot], cube, today)
        db.commit()
        print(
            f"Seeded: admin {ADMIN[0]} / {ADMIN[1]}, user {DEMO[0]} / {DEMO[1]}, "
            f"cube token {DEMO_CUBE_TOKEN}, {sessions} history sessions"
        )
    finally:
        db.close()


if __name__ == "__main__":
    seed()
