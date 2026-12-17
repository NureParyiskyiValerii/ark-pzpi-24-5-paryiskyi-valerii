"""Request-scoped dependencies: DB session, current user, administrator check, current device."""

import ipaddress
import uuid
from typing import Annotated

import jwt
from fastapi import Depends, Header, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import Device, User
from app.models.enums import UserRole
from app.services.devices import DeviceService

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{get_settings().api_prefix}/auth/login", auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(db: DbSession, token: Annotated[str | None, Depends(oauth2_scheme)]) -> User:
    """Resolve the bearer JWT into an active user or answer 401."""
    if not token:
        raise AuthenticationError()
    try:
        user_id = uuid.UUID(decode_access_token(token)["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise AuthenticationError() from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_admin(user: CurrentUser) -> User:
    """Allow the request only for administrators (403 otherwise)."""
    if user.role != UserRole.ADMIN:
        raise PermissionDeniedError()
    return user


AdminUser = Annotated[User, Depends(require_admin)]


def get_current_device(
    db: DbSession,
    x_device_token: Annotated[str | None, Header(description="Токен, виданий пристрою під час прив’язки")] = None,
) -> Device:
    """Authenticate an IoT device by its ``X-Device-Token`` header."""
    return DeviceService(db).authenticate(x_device_token)


CurrentDevice = Annotated[Device, Depends(get_current_device)]


def client_ip(request: Request) -> str | None:
    """Client address for the audit log (``None`` if it is not a valid IP, e.g. in tests)."""
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


ClientIp = Annotated[str | None, Depends(client_ip)]
