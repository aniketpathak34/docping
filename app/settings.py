"""One Settings object, read from the environment, validated at import.

If the environment is wrong the app refuses to start. It never boots into a
half-configured state and discovers it during a patient lookup.
"""
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ── identity ────────────────────────────────────────────────────────
    env: Literal["local", "staging", "production"] = "local"
    debug: bool = False
    service_name: str = "zbridge"

    # ── stores ──────────────────────────────────────────────────────────
    database_url: str = "postgresql+asyncpg://zbridge:zbridge@postgres:5432/zbridge"
    redis_url: str = "redis://redis:6379/0"

    # ── security ────────────────────────────────────────────────────────
    # Used to sign admin sessions and to encrypt connection secrets at rest.
    secret_key: str = "dev-only-change-me"
    admin_user: str = "admin"
    admin_password: str = "admin"

    # ── timing (every number that controls latency lives here) ──────────
    request_deadline_ms: int = 10_000   # total budget for one API request
    vendor_timeout_ms: int = 8_000      # ceiling for a single vendor call
    vendor_connect_ms: int = 3_000
    vendor_max_retries: int = 3
    vendor_pool_size: int = 100         # keep-alive connections per process

    # ── caching (the "few queries" dial) ────────────────────────────────
    config_cache_ttl: int = 300         # tenant+connection bundle
    apikey_cache_ttl: int = 300
    token_skew_pct: int = 10            # refresh at 90% of token lifetime

    # ── schema ──────────────────────────────────────────────────────────
    # `create_all` on boot is convenient locally and WRONG anywhere real: it
    # creates missing tables but never alters an existing one, so a new column
    # silently does not appear. Alembic owns the schema outside local.
    auto_create_schema: bool = True

    # ── observability ───────────────────────────────────────────────────
    # One `api_log` row per product API call. Off makes the service forget
    # its own history, so leave it on outside of load tests.
    api_log_enabled: bool = True

    # ── resilience ──────────────────────────────────────────────────────
    breaker_fail_threshold: int = 5     # failures before the breaker opens
    breaker_window_s: int = 30
    breaker_reset_s: int = 30
    vendor_max_concurrency: int = 20    # bulkhead: per-vendor, per-process

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        """Accept the connection string a managed host hands you, verbatim.

        Render, Heroku and Fly all publish `postgres://` or `postgresql://`.
        SQLAlchemy's async engine needs the driver named explicitly, and
        without it silently reaches for psycopg2 and dies at boot.

        `sslmode` is libpq's spelling and asyncpg rejects it as an unexpected
        keyword, so it is translated rather than passed through — pasting the
        External URL should not be the thing that breaks the deploy.
        """
        if value.startswith("postgres://"):
            value = "postgresql://" + value[len("postgres://"):]
        if value.startswith("postgresql://"):
            value = "postgresql+asyncpg://" + value[len("postgresql://"):]

        parts = urlsplit(value)
        if not parts.query:
            return value
        query = [(k, v) for k, v in parse_qsl(parts.query) if k != "sslmode"]
        mode = dict(parse_qsl(parts.query)).get("sslmode")
        if mode and mode not in ("disable", "allow", "prefer"):
            query.append(("ssl", "true"))
        return urlunsplit(parts._replace(query=urlencode(query)))

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
