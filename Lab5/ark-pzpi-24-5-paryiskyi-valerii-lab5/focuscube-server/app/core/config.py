"""Application settings loaded from environment variables (or a local .env file)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed configuration of the FocusCube server.

    Every field can be overridden with an environment variable of the same name
    in upper case, e.g. ``DATABASE_URL`` or ``JWT_SECRET``.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "FocusCube API"
    api_prefix: str = "/api/v1"
    debug: bool = False

    database_url: str = "postgresql+psycopg://focuscube:focuscube@localhost:5432/focuscube"

    jwt_secret: str = "change-me-in-production-use-a-long-random-value"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60

    pairing_code_minutes: int = 10
    max_events_per_batch: int = 500

    ollama_url: str = "http://host.docker.internal:11434"
    backup_dir: str = "backups"
    secrets_dir: str = "secrets"  # JWT signing keys (owner-only file)
    tls_dir: str = "certs"  # certificate and key of the reverse proxy, shared with Nginx

    default_locale: str = "uk"
    supported_locales: tuple[str, ...] = ("uk", "en")


@lru_cache
def get_settings() -> Settings:
    """Return a cached settings instance (read once per process)."""
    return Settings()
