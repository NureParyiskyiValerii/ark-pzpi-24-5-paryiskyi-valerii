"""Registration, login, profile management, GDPR export and consents."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.errors import AuthenticationError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Device, FocusSession, Mode, Project, Task, User
from app.models.enums import ConsentType
from app.repositories import (
    ConsentRepository,
    DeviceRepository,
    FocusSessionRepository,
    ModeRepository,
    ProjectRepository,
    TaskRepository,
    UserRepository,
)
from app.schemas.common import PageParams
from app.schemas.user import UserAdminUpdate, UserRegister, UserUpdateMe
from app.services.audit import AuditService
from app.services.planning import DEFAULT_MODES
from app.services.settings import SettingsService


class AuthService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.users = UserRepository(session)

    def register(self, data: UserRegister) -> User:
        """Create the account, the starter set of modes and the data-processing consent in one transaction."""
        if not SettingsService(self.session).current().registration_open:
            raise PermissionDeniedError("registration_closed")
        email = data.email.lower()
        if self.users.get_by_email(email):
            raise ConflictError("email_taken")
        user = self.users.create(
            email=email,
            password_hash=hash_password(data.password),
            display_name=data.display_name,
            locale=data.locale,
            timezone=data.timezone,
        )
        modes = ModeRepository(self.session)
        for mode in DEFAULT_MODES:
            modes.create(user_id=user.id, **mode)
        ConsentRepository(self.session).create(
            user_id=user.id, consent_type=ConsentType.DATA_PROCESSING, granted_at=datetime.now(UTC)
        )
        self.session.commit()
        return user

    def login(self, email: str, password: str) -> tuple[str, int]:
        """Check the credentials and return a JWT access token with its lifetime."""
        user = self.users.get_by_email(email)
        if user is None or not verify_password(password, user.password_hash):
            raise AuthenticationError("invalid_credentials")
        if not user.is_active:
            raise AuthenticationError("inactive_user")
        return create_access_token(user.id, user.role.value)


class UserService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.users = UserRepository(session)

    def get(self, user_id: uuid.UUID) -> User:
        user = self.users.get(user_id)
        if user is None:
            raise NotFoundError(entity="user")
        return user

    def update_me(self, user: User, data: UserUpdateMe) -> User:
        values = data.model_dump(exclude_unset=True)
        if "password" in values:
            values["password_hash"] = hash_password(values.pop("password"))
        user = self.users.update(user, values)
        self.session.commit()
        return user

    def delete(self, user: User) -> None:
        """Right to erasure: all personal rows are removed by ON DELETE CASCADE."""
        self.users.delete(user)
        self.session.commit()

    def export(self, user: User) -> dict[str, Any]:
        """Right to data portability: everything the system stores about the user as JSON."""
        page = PageParams(limit=10_000, offset=0)

        def dump(repo, model) -> list[dict[str, Any]]:
            rows, _ = repo.list(filters=[model.user_id == user.id], limit=page.limit, offset=0)
            return [
                {c.name: getattr(row, c.name) for c in model.__table__.columns if c.name != "token_hash"}
                for row in rows
            ]

        profile = {c.name: getattr(user, c.name) for c in User.__table__.columns if c.name != "password_hash"}
        return {
            "exported_at": datetime.now(UTC),
            "profile": profile,
            "consents": [
                {"type": c.consent_type, "granted_at": c.granted_at, "revoked_at": c.revoked_at} for c in user.consents
            ],
            "projects": dump(ProjectRepository(self.session), Project),
            "tasks": dump(TaskRepository(self.session), Task),
            "modes": dump(ModeRepository(self.session), Mode),
            "devices": dump(DeviceRepository(self.session), Device),
            "focus_sessions": dump(FocusSessionRepository(self.session), FocusSession),
        }

    # ------------------------------------------------------------ administration
    def list_all(self, page: PageParams, search: str | None) -> tuple[list[User], int]:
        filters = []
        if search:
            pattern = f"%{search.lower()}%"
            filters.append(or_(User.email.ilike(pattern), User.display_name.ilike(pattern)))
        return self.users.list(filters=filters, order_by=[User.created_at.desc()], limit=page.limit, offset=page.offset)

    def admin_update(self, user_id: uuid.UUID, data: UserAdminUpdate, admin: User, ip: str | None = None) -> User:
        """Change role, activity or name; an administrator cannot demote or block themselves."""
        changes = data.model_dump(exclude_unset=True)
        if user_id == admin.id and (changes.get("is_active") is False or changes.get("role", admin.role) != admin.role):
            raise ConflictError("cannot_modify_self")
        user = self.get(user_id)
        diff = {
            key: {"old": _plain(getattr(user, key)), "new": _plain(value)}
            for key, value in changes.items()
            if getattr(user, key) != value
        }
        user = self.users.update(user, changes)
        if diff:
            AuditService(self.session).log(admin, "user.update", "user", user.id, diff, ip)
        self.session.commit()
        return user

    def admin_delete(self, user_id: uuid.UUID, admin: User, ip: str | None = None) -> None:
        if user_id == admin.id:
            raise ConflictError("cannot_modify_self")
        user = self.get(user_id)
        AuditService(self.session).log(admin, "user.delete", "user", user.id, {"email": user.email}, ip)
        self.delete(user)


class ConsentService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.consents = ConsentRepository(session)

    def grant(self, user: User, consent_type: ConsentType):
        """Idempotent: granting an already active consent returns the existing record."""
        existing = self.consents.get_active(user.id, consent_type)
        if existing:
            return existing
        consent = self.consents.create(user_id=user.id, consent_type=consent_type, granted_at=datetime.now(UTC))
        self.session.commit()
        return consent

    def revoke(self, user: User, consent_type: ConsentType):
        consent = self.consents.get_active(user.id, consent_type)
        if consent is None:
            raise NotFoundError(entity="consent")
        consent = self.consents.update(consent, {"revoked_at": datetime.now(UTC)})
        self.session.commit()
        return consent


def _plain(value: Any) -> Any:
    """Enum members are stored in the audit log by their value."""
    return getattr(value, "value", value)
