"""Resolve an API key to everything a request needs — in one cached lookup.

This is the single most important performance decision in the service.

One Redis key holds the whole bundle for an API key: the organisation, and
every MEMBER it owns with that member's connection folded in. So a warm
request performs:

    1 Redis GET   ->  auth + organisation + member + connection + credentials
    0 database queries

The bundle is keyed by `member_id`, because that is the one identifier every
API call carries. Resolving a member is a dict access, not a join.

The connection is denormalised onto each member deliberately: connections are
few, the duplication is small, and it removes the second lookup from the hot
path entirely.

Credentials stay ENCRYPTED inside the cached bundle and are decrypted only at
the moment a connector needs them — so a Redis compromise on its own does not
yield usable vendor credentials.
"""
import logging

import orjson
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core import cache
from app.core.crypto import decrypt, encrypt, hash_key
from app.core.db import SessionLocal
from app.settings import settings

log = logging.getLogger("zbridge.config")


def _key(key_hash: str) -> str:
    return f"auth:{key_hash}"


async def resolve(api_key: str) -> dict | None:
    """API key -> {org_id, org_name, members: {uuid: {...}}} or None.

    Returns plain dicts, never ORM instances — nothing here can lazy-load and
    trigger a surprise query later in the request.
    """
    key_hash = hash_key(api_key)

    cached = await cache.get_json(_key(key_hash))
    if cached is not None:
        return cached or None  # {} is a cached negative result

    bundle = await _load_from_db(key_hash)
    # Cache negatives too, briefly: a scanner hammering bad keys must not turn
    # into one database query per attempt.
    await cache.set_json(
        _key(key_hash), bundle or {},
        ttl=settings.apikey_cache_ttl if bundle else 30,
    )
    return bundle


async def _load_from_db(key_hash: str) -> dict | None:
    from app.models import ApiKey, Connection

    async with SessionLocal() as s:
        row = (
            await s.execute(
                select(ApiKey)
                .where(ApiKey.key_hash == key_hash, ApiKey.active.is_(True))
                .options(selectinload(ApiKey.organization))
            )
        ).scalar_one_or_none()
        if row is None or not row.organization.active:
            return None

        conns = (
            await s.execute(
                select(Connection)
                .where(
                    Connection.organization_id == row.organization_id,
                    Connection.active.is_(True),
                )
                .options(selectinload(Connection.members))
            )
        ).scalars().all()

    members: dict[str, dict] = {}
    for c in conns:
        connection = {
            "connection_id": str(c.id),
            "ehr": c.ehr,
            "label": c.label,
            "app_type": c.app_type,
            "env": c.env,
            "base_url_override": c.base_url_override,
            "auth_url_override": c.auth_url_override,
            "auth_kind": c.auth_kind,
            "config": c.config or {},
            "secrets_enc": encrypt(_dumps(c.secrets or {})),
        }
        for m in c.members:
            if not m.active:
                continue
            members[str(m.id)] = {
                "member_id": str(m.id),
                "name": m.name,
                "is_healthy": m.is_healthy,
                "health_checked_at": (m.health_checked_at.isoformat()
                                      if m.health_checked_at else None),
                "health_message": m.health_message,
                "config": m.config or {},
                "secrets_enc": encrypt(_dumps(m.secrets or {})),
                "connection": connection,
            }

    return {
        "org_id": str(row.organization_id),
        "org_name": row.organization.name,
        "members": members,
    }


def _dumps(d: dict) -> str:
    return orjson.dumps(d).decode()


def decrypt_secrets(secrets_enc: str) -> dict:
    if not secrets_enc:
        return {}
    try:
        return orjson.loads(decrypt(secrets_enc))
    except Exception:
        log.warning("could not decrypt secrets — treating as empty")
        return {}


async def invalidate(key_hash: str) -> None:
    """Call after any admin change to an organisation, key, connector or
    member."""
    await cache.delete(_key(key_hash))


async def invalidate_all() -> None:
    try:
        client = cache.client()
        keys = [k async for k in client.scan_iter(match="auth:*", count=500)]
        if keys:
            await client.delete(*keys)
    except Exception:
        pass
