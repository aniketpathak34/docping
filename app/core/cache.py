"""Redis — the reason this service makes almost no database queries.

Holds: tenant/connection config, api-key lookups, vendor tokens, single-flight
locks, circuit-breaker state, idempotency records.

Never holds PHI. Clinical data is not cached: a stale allergy list is a safety
hazard, and cached PHI is a compliance liability.

Every function degrades instead of raising. If Redis is down the service gets
slower (falls back to Postgres), it does not get wrong.
"""
import orjson
import redis.asyncio as aioredis

from app.settings import settings

_pool: aioredis.Redis | None = None


def client() -> aioredis.Redis:
    global _pool
    if _pool is None:
        _pool = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=False,
            max_connections=50,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
    return _pool


async def get_json(key: str) -> dict | list | None:
    try:
        raw = await client().get(key)
        return orjson.loads(raw) if raw else None
    except Exception:
        return None  # degrade: treat as a miss


async def set_json(key: str, value, ttl: int) -> None:
    try:
        await client().set(key, orjson.dumps(value), ex=ttl)
    except Exception:
        pass  # degrade: the next read just misses again


async def delete(*keys: str) -> None:
    try:
        if keys:
            await client().delete(*keys)
    except Exception:
        pass


async def lock(key: str, ttl: int = 10) -> bool:
    """Single-flight primitive. Returns True to exactly one caller.

    This is what stops 100 concurrent requests from doing 100 token refreshes.
    """
    try:
        return bool(await client().set(f"lock:{key}", b"1", ex=ttl, nx=True))
    except Exception:
        return True  # degrade: allow the work rather than block the request


async def unlock(key: str) -> None:
    await delete(f"lock:{key}")


async def ping() -> bool:
    try:
        return bool(await client().ping())
    except Exception:
        return False


async def close() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None
