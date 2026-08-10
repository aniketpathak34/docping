"""One Settings object, read from the environment, validated at import.

If the environment is wrong the app refuses to start. It never boots into a
half-configured state and discovers it during a patient lookup.
"""
from functools import lru_cache
from typing import Literal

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

    # ── resilience ──────────────────────────────────────────────────────
    breaker_fail_threshold: int = 5     # failures before the breaker opens
    breaker_window_s: int = 30
    breaker_reset_s: int = 30
    vendor_max_concurrency: int = 20    # bulkhead: per-vendor, per-process

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
