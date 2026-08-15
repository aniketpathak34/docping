"""Signing keys as rows, not as a blob inside a connection's secrets.

A key has a lifecycle the credentials around it do not — generated,
published, rotated with an overlap, retired — and rows are what make that
history visible. Two concrete wins over the JSON blob it replaces:

  * the JWKS endpoint reads every active key with ONE indexed query, instead
    of decrypting every connection's secrets to look for one field;
  * an overlap is `active=true` on two rows with different `kid`s, rather
    than a `previous_private_key` key that only ever holds one.

The PRIVATE half is encrypted at rest. The public half is a plain JWK — it is
published to the world by design, so encrypting it would only slow the
endpoint that serves it.
"""
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.core import keys
from app.core.db import SessionLocal
from app.models import SigningKey

log = logging.getLogger("zbridge.signing")


async def active_for(connection_id) -> list[SigningKey]:
    """Every live key for one connection, newest first."""
    async with SessionLocal() as s:
        return list((await s.execute(
            select(SigningKey)
            .where(SigningKey.connection_id == connection_id,
                   SigningKey.active.is_(True))
            .order_by(SigningKey.created_at.desc())
        )).scalars())


async def all_public_jwks() -> list[dict]:
    """Public half of every active key, for the shared JWKS document."""
    async with SessionLocal() as s:
        rows = (await s.execute(
            select(SigningKey).where(SigningKey.active.is_(True))
            .order_by(SigningKey.kid)
        )).scalars()
        return [r.public_jwk for r in rows if r.public_jwk]


async def generate(connection_id, *, algorithm: str = "RS384") -> SigningKey:
    """Mint a key and publish it immediately.

    Existing keys stay active on purpose: the vendor has not re-fetched the
    JWKS yet, and retiring the old key in the same breath would 401 every
    call until they do. `retire_previous` ends the overlap.
    """
    pem = keys.generate_private_pem()
    row = SigningKey(
        connection_id=connection_id,
        kid=keys.thumbprint(pem),
        algorithm=algorithm,
        private_key={"pem": pem},
        public_jwk=keys.public_jwk(pem),
        active=True,
    )
    async with SessionLocal() as s:
        s.add(row)
        await s.commit()
        await s.refresh(row)
    log.info("signing key generated conn=%s kid=%s", connection_id, row.kid[:12])
    return row


async def import_pem(connection_id, pem: str) -> SigningKey:
    """Adopt a key issued elsewhere. Validated first, so a bad paste fails
    here rather than as an opaque vendor 401 days later."""
    pem = keys.validate_private_pem(pem)
    row = SigningKey(
        connection_id=connection_id,
        kid=keys.thumbprint(pem),
        algorithm=keys.ALGORITHM,
        private_key={"pem": pem},
        public_jwk=keys.public_jwk(pem),
        active=True,
    )
    async with SessionLocal() as s:
        s.add(row)
        await s.commit()
        await s.refresh(row)
    return row


async def retire(key_id) -> None:
    """End a key's life. Kept as a row — a retired key is how you explain an
    assertion signed last week."""
    async with SessionLocal() as s:
        row = await s.get(SigningKey, key_id)
        if row is not None:
            row.active = False
            row.retired_at = datetime.now(tz=timezone.utc)
            await s.commit()


async def signing_pem(connection_id) -> str | None:
    """The PEM to sign with: the newest active key for this connection."""
    rows = await active_for(connection_id)
    return rows[0].private_key.get("pem") if rows else None


async def migrate_from_secrets() -> int:
    """Move keys out of `connection.secrets` into rows. Idempotent.

    Run once at boot: a connector created before this table existed keeps its
    key in the encrypted blob, and would otherwise stop being published the
    moment the JWKS endpoint starts reading rows instead.
    """
    from app.models import Connection

    moved = 0
    async with SessionLocal() as s:
        conns = (await s.execute(select(Connection))).scalars().all()
        for conn in conns:
            secrets = dict(conn.secrets or {})
            pems = [p for p in (secrets.get("private_key"),
                                secrets.get("previous_private_key")) if p]
            if not pems:
                continue
            existing = {k.kid for k in (await s.execute(
                select(SigningKey).where(SigningKey.connection_id == conn.id)
            )).scalars()}
            for pem in pems:
                try:
                    kid = keys.thumbprint(pem)
                except Exception:
                    log.warning("unreadable key on connection %s — left in place", conn.id)
                    continue
                if kid in existing:
                    continue
                s.add(SigningKey(
                    connection_id=conn.id, kid=kid, algorithm=keys.ALGORITHM,
                    private_key={"pem": pem}, public_jwk=keys.public_jwk(pem),
                    active=True,
                ))
                moved += 1
        if moved:
            await s.commit()
    if moved:
        log.info("migrated %s signing key(s) out of connection.secrets", moved)
    return moved
