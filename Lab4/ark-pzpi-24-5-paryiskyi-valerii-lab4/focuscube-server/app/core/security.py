"""Password hashing, JWT access tokens and opaque device/pairing secrets."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a password with Argon2id (salt is generated and embedded automatically)."""
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return True when ``password`` matches the stored Argon2 hash."""
    try:
        return _password_hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def create_access_token(user_id: uuid.UUID, role: str) -> tuple[str, int]:
    """Issue a signed JWT for a user. Returns the token and its lifetime in seconds."""
    settings = get_settings()
    lifetime = timedelta(minutes=settings.access_token_minutes)
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "role": role, "iat": now, "exp": now + lifetime}
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> dict:
    """Validate the signature and expiry of a JWT and return its claims.

    Raises ``jwt.PyJWTError`` when the token is invalid or expired.
    """
    settings = get_settings()
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


def sha256_hex(value: str) -> str:
    """Deterministic hash used for device tokens and pairing codes (they are high-entropy or short-lived)."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_device_token() -> str:
    """Return a new random device token; only its hash is stored in the database."""
    return secrets.token_urlsafe(32)


def generate_pairing_code() -> str:
    """Return a random 6-digit code that is easy to type on a phone or a serial console."""
    return f"{secrets.randbelow(1_000_000):06d}"
