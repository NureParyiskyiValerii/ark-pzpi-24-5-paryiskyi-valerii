"""JWT signing keys with rotation.

A new key signs every new access token, while keys retired by a rotation still verify the tokens
they issued until those tokens expire. Users therefore stay signed in during a rotation, and a
leaked key stops working at most one token lifetime after it is replaced.

The keys live in a JSON file readable only by the server. Before the first rotation the store
falls back to the ``JWT_SECRET`` environment variable, recorded under the key id ``env``.
"""

import json
import os
import secrets
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

LEGACY_KID = "env"


@dataclass
class SigningKey:
    kid: str
    secret: str | None  # None for the legacy key: its secret is the JWT_SECRET variable
    created_at: datetime
    retired_at: datetime | None = None


class SigningKeyStore:
    """Signing keys kept in one file; safe to share between worker processes."""

    def __init__(self, path: Path, fallback_secret: str, token_lifetime: timedelta) -> None:
        self.path = path
        self.fallback_secret = fallback_secret
        self.token_lifetime = token_lifetime
        self._lock = threading.Lock()
        self._cache: tuple[int, list[SigningKey]] | None = None

    # ---------------------------------------------------------------- reading
    def _load(self) -> list[SigningKey]:
        """Keys from the file, re-read only when another process has changed it."""
        try:
            stamp = self.path.stat().st_mtime_ns
        except FileNotFoundError:
            return []
        if self._cache and self._cache[0] == stamp:
            return self._cache[1]
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        keys = [
            SigningKey(
                kid=item["kid"],
                secret=item.get("secret"),
                created_at=datetime.fromisoformat(item["created_at"]),
                retired_at=datetime.fromisoformat(item["retired_at"]) if item.get("retired_at") else None,
            )
            for item in raw.get("keys", [])
        ]
        self._cache = (stamp, keys)
        return keys

    def _secret_of(self, key: SigningKey) -> str:
        return key.secret if key.secret is not None else self.fallback_secret

    def active(self) -> tuple[str, str]:
        """Key id and secret that sign new tokens."""
        for key in self._load():
            if key.retired_at is None:
                return key.kid, self._secret_of(key)
        return LEGACY_KID, self.fallback_secret

    def verification_secret(self, kid: str | None, now: datetime | None = None) -> str | None:
        """Secret for a token's key id, or None if the key is unknown or retired too long ago."""
        now = now or datetime.now(UTC)
        kid = kid or LEGACY_KID  # tokens issued before key ids were introduced
        keys = self._load()
        if not keys:
            return self.fallback_secret if kid == LEGACY_KID else None
        for key in keys:
            if key.kid != kid:
                continue
            if key.retired_at is not None and now - key.retired_at > self.token_lifetime:
                return None
            return self._secret_of(key)
        return None

    # ---------------------------------------------------------------- rotation
    def rotate(self, now: datetime | None = None) -> str:
        """Create a new signing key, retire the current one and drop keys no token can still use."""
        now = now or datetime.now(UTC)
        with self._lock:
            keys = list(self._load())
            if not keys:  # the variable-based key becomes an ordinary retired key
                keys.append(SigningKey(LEGACY_KID, None, datetime.fromtimestamp(0, UTC)))
            for key in keys:
                if key.retired_at is None:
                    key.retired_at = now
            keys = [k for k in keys if k.retired_at is None or now - k.retired_at <= self.token_lifetime]
            new = SigningKey(kid=secrets.token_hex(4), secret=secrets.token_urlsafe(48), created_at=now)
            keys.append(new)
            self._save(keys)
            return new.kid

    def _save(self, keys: list[SigningKey]) -> None:
        """Write atomically with owner-only permissions, so a crash never leaves a half-written file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "keys": [
                {
                    "kid": k.kid,
                    "secret": k.secret,
                    "created_at": k.created_at.isoformat(),
                    "retired_at": k.retired_at.isoformat() if k.retired_at else None,
                }
                for k in keys
            ]
        }
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
        os.replace(tmp, self.path)
        self._cache = None

    # ---------------------------------------------------------------- administration
    def describe(self, now: datetime | None = None) -> list[dict]:
        """Keys without their secrets, for the administrator."""
        now = now or datetime.now(UTC)
        keys = self._load() or [SigningKey(LEGACY_KID, None, datetime.fromtimestamp(0, UTC))]
        return [
            {
                "kid": k.kid,
                "source": "environment" if k.secret is None else "file",
                "created_at": None if k.created_at.timestamp() == 0 else k.created_at,
                "retired_at": k.retired_at,
                "active": k.retired_at is None,
                "verifies_until": k.retired_at + self.token_lifetime if k.retired_at else None,
            }
            for k in keys
        ]
