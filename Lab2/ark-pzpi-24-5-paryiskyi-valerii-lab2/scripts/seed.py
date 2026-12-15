"""Fill the database with demo data for manual testing and the video demonstration.

Usage:  python -m scripts.seed
Creates an administrator, a demo user with projects, tasks, a paired cube, face settings,
focus sessions and raw device events. Running it twice is safe (existing users are skipped).
"""

from datetime import UTC, datetime, timedelta

from app.db.session import SessionLocal
from app.models import DeviceEvent, FaceMapping
from app.models.enums import DeviceStatus, DeviceType, EventType, SessionSource, SessionState, UserRole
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


def ensure_user(db, email: str, password: str, name: str):
    existing = UserRepository(db).get_by_email(email)
    if existing:
        return existing, False
    return AuthService(db).register(UserRegister(email=email, password=password, display_name=name)), True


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

        projects = ProjectRepository(db)
        study = projects.create(user_id=user.id, name="University", color="#1E88E5")
        work = projects.create(user_id=user.id, name="Freelance", color="#43A047")
        tasks = TaskRepository(db)
        lab = tasks.create(
            user_id=user.id, project_id=study.id, title="Lab 2: database and API", priority=1, status="in_progress"
        )
        tasks.create(user_id=user.id, project_id=study.id, title="Seminar 2 talk", priority=2)
        bot = tasks.create(user_id=user.id, project_id=work.id, title="Telegram bot: fixes", priority=2)

        modes, _ = ModeRepository(db).list(filters=[ModeRepository.model.user_id == user.id], limit=10)
        by_type = {m.mode_type.value: m for m in modes}
        cube = DeviceRepository(db).create(
            user_id=user.id,
            hardware_id="24:6F:28:AA:10:01",
            device_type=DeviceType.CUBE,
            name="FocusCube (Wokwi)",
            firmware_version="0.1.0",
            status=DeviceStatus.ACTIVE,
        )
        order = ["work", "short_break", "long_break", "meeting", "study", "idle"]
        db.add_all(FaceMapping(device_id=cube.id, face_index=i + 1, mode_id=by_type[t].id) for i, t in enumerate(order))

        sessions = FocusSessionRepository(db)
        start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(hours=5)
        seq = 0
        for index, task in enumerate([lab, lab, bot]):
            begin = start + timedelta(minutes=40 * index)
            session = sessions.create(
                user_id=user.id,
                task_id=task.id,
                mode_id=by_type["work"].id,
                device_id=cube.id,
                source=SessionSource.CUBE,
                state=SessionState.COMPLETED,
                planned_duration_seconds=1500,
                started_at=begin,
                ended_at=begin + timedelta(minutes=25),
            )
            for event_type, offset in (
                (EventType.FACE_CHANGED, 0),
                (EventType.TAP, 10),
                (EventType.TAP, 12),
                (EventType.TIMER_FINISHED, 25),
            ):
                seq += 1
                db.add(
                    DeviceEvent(
                        device_id=cube.id,
                        session_id=session.id,
                        seq=seq,
                        event_type=event_type,
                        payload={"face": 1},
                        device_time=begin + timedelta(minutes=offset),
                    )
                )
        db.commit()
        print(f"Seeded: admin {ADMIN[0]} / {ADMIN[1]}, user {DEMO[0]} / {DEMO[1]}")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
