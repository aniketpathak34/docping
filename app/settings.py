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

        `sslmode` and `channel_binding` are libpq spellings. asyncpg is not
        built on libpq, so SQLAlchemy forwards them to `asyncpg.connect()` as
        unrecognised keyword arguments and the process dies on a TypeError
        before it ever opens a connection. Neon puts both in the string its
        copy button gives you, so they are dropped here rather than passed
        through — pasting the External URL should not break the deploy.

        `sslmode` still carries meaning, so it becomes asyncpg's `ssl`. The
        VALUE is passed through untouched: asyncpg's `ssl` takes libpq's own
        vocabulary (disable / allow / prefer / require / verify-ca /
        verify-full) and rejects anything else, so `ssl=true` — the obvious
        translation — is a ClientConfigurationError, not a working connection.

        `channel_binding` has no asyncpg equivalent and is discarded. It only
        hardens SCRAM against a MITM that already holds the server's TLS key;
        `ssl=require` is what actually carries the encryption here.
        """
        if value.startswith("postgres://"):
            value = "postgresql://" + value[len("postgres://"):]
        if value.startswith("postgresql://"):
            value = "postgresql+asyncpg://" + value[len("postgresql://"):]

        libpq_only = {"sslmode", "channel_binding"}

        parts = urlsplit(value)
        if not parts.query:
            return value
        params = parse_qsl(parts.query)
        query = [(k, v) for k, v in params if k not in libpq_only]
        mode = dict(params).get("sslmode")
        if mode:
            query.append(("ssl", mode))
        return urlunsplit(parts._replace(query=urlencode(query)))

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
