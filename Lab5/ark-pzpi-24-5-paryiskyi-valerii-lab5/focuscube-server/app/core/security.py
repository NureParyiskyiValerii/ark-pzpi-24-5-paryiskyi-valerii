"""Password hashing, JWT access tokens and opaque device/pairing secrets."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings
from app.core.signing_keys import SigningKeyStore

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


@lru_cache
def signing_keys() -> SigningKeyStore:
    """The process-wide store of JWT signing keys."""
    settings = get_settings()
    return SigningKeyStore(
        Path(settings.secrets_dir) / "jwt_keys.json",
        settings.jwt_secret,
        timedelta(minutes=settings.access_token_minutes),
    )


def create_access_token(user_id: uuid.UUID, role: str) -> tuple[str, int]:
    """Issue a signed JWT for a user. Returns the token and its lifetime in seconds.

    The header carries the id of the signing key (``kid``), so tokens stay verifiable after a rotation.
    """
    settings = get_settings()
    lifetime = timedelta(minutes=settings.access_token_minutes)
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "role": role, "iat": now, "exp": now + lifetime}
    kid, secret = signing_keys().active()
    token = jwt.encode(payload, secret, algorithm=settings.jwt_algorithm, headers={"kid": kid})
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> dict:
    """Validate the signature and expiry of a JWT and return its claims.

    Raises ``jwt.PyJWTError`` when the token is invalid, expired or signed with an unknown key.
    """
    settings = get_settings()
    kid = jwt.get_unverified_header(token).get("kid")
    secret = signing_keys().verification_secret(kid)
    if secret is None:
        raise jwt.InvalidTokenError("unknown or retired signing key")
    return jwt.decode(token, secret, algorithms=[settings.jwt_algorithm])


def sha256_hex(value: str) -> str:
    """Deterministic hash used for device tokens and pairing codes (they are high-entropy or short-lived)."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_device_token() -> str:
    """Return a new random device token; only its hash is stored in the database."""
    return secrets.token_urlsafe(32)


def generate_pairing_code() -> str:
    """Return a random 6-digit code that is easy to type on a phone or a serial console."""
    return f"{secrets.randbelow(1_000_000):06d}"
