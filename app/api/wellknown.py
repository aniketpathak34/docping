"""Public key material.

    GET /all-known-jwks                              every connector's keys
    GET /.well-known/jwks/{connection_id}.json       one connector's keys

Both are deliberately UNAUTHENTICATED: these are the URLs you paste into
eClinicalWorks, Epic or Cerner, and their servers fetch them with no
credentials of ours. Only public keys are exposed — the private half never
leaves the encrypted column.

`/all-known-jwks` is the one to register. A single URL means one thing to
configure per vendor, and `kid` selection still resolves the right key: every
assertion we sign names its key in the header, so a vendor holding fifty of our
keys picks the correct one.

The trade-off it accepts: a vendor fetching the shared document can see how
many connectors exist. Public keys reveal nothing about the practices behind
them, but the count is visible. The per-connection URL remains available for
anyone who wants a vendor to see only its own key.
"""
import logging

from fastapi import APIRouter, Response
from sqlalchemy import select

from app.core import cache, keys
from app.core.db import SessionLocal

log = logging.getLogger("zbridge.jwks")

router = APIRouter(tags=["system"])

# Vendors poll these. A short cache keeps a busy fetcher off the database
# without making a rotation slow to take effect.
_CACHE_KEY = "jwks:all"
_CACHE_TTL = 120


def _document(pems: list[str]) -> dict:
    """Build a JWKS, deduplicated by `kid` and ordered stably.

    Stable order matters: a document that reshuffles on every request defeats
    HTTP caching at the vendor and makes diffing impossible.
    """
    seen, unique = set(), []
    for pem in pems:
        if not pem:
            continue
        try:
            kid = keys.thumbprint(pem)
        except Exception:
            # A malformed key must not take down the whole document — the
            # other connectors still need theirs served.
            log.warning("skipping an unreadable signing key")
            continue
        if kid not in seen:
            seen.add(kid)
            unique.append((kid, pem))
    return {"keys": [keys.public_jwk(pem) for _, pem in sorted(unique)]}


def _pems_of(row) -> list[str]:
    secrets = row.secrets or {}
    # `previous_private_key` is present only during a rotation overlap, so
    # assertions signed with the old key keep verifying until the vendor picks
    # up the new one.
    return [secrets.get("private_key"), secrets.get("previous_private_key")]


async def _row_jwks() -> list[dict]:
    """Public keys straight from `signing_key` — one indexed query, no
    decryption of anything."""
    from app.core import signing

    try:
        return await signing.all_public_jwks()
    except Exception:
        log.warning("signing_key read failed; falling back to secrets", exc_info=True)
        return []


async def _all_pems() -> list[str]:
    from app.models import Connection, Member

    async with SessionLocal() as s:
        connections = (await s.execute(
            select(Connection).where(Connection.active.is_(True))
        )).scalars().all()
        # Members carry their own key only for vendors that issue credentials
        # per practice — but when they do, that key signs real assertions and
        # must be published, or it could never be verified.
        members = (await s.execute(
            select(Member).where(Member.active.is_(True))
        )).scalars().all()

    pems: list[str] = []
    for row in (*connections, *members):
        pems.extend(_pems_of(row))
    return [p for p in pems if p]


@router.get("/all-known-jwks",
            summary="Public keys for every connector — register this URL with vendors")
async def all_known_jwks(response: Response) -> dict:
    response.headers["Cache-Control"] = f"public, max-age={_CACHE_TTL}"

    cached = await cache.get_json(_CACHE_KEY)
    if cached is not None:
        return cached

    # Rows first. The secrets blob is only consulted for connectors created
    # before signing keys had a table of their own, so a half-migrated
    # deployment still publishes everything.
    jwks = await _row_jwks()
    document = ({"keys": jwks} if jwks else _document(await _all_pems()))
    await cache.set_json(_CACHE_KEY, document, ttl=_CACHE_TTL)
    return document


@router.get("/.well-known/jwks/{connection_id}.json",
            summary="Public keys for one connector (scoped alternative)")
async def connector_jwks(connection_id: str, response: Response) -> dict:
    from app.models import Connection

    response.headers["Cache-Control"] = f"public, max-age={_CACHE_TTL}"

    try:
        async with SessionLocal() as s:
            conn = (await s.execute(
                select(Connection).where(Connection.id == connection_id)
            )).scalar_one_or_none()
    except Exception:
        # A malformed uuid must not 500 a public endpoint.
        return {"keys": []}

    if conn is None:
        # An empty set rather than a 404: an unknown id must not confirm or
        # deny that a connector exists.
        return {"keys": []}

    # Include this connector's members, so a per-practice key is served by the
    # scoped URL as well as the shared one.
    from app.models import Member

    pems = _pems_of(conn)
    async with SessionLocal() as s:
        members = (await s.execute(
            select(Member).where(Member.connection_id == conn.id,
                                 Member.active.is_(True))
        )).scalars().all()
    for m in members:
        pems.extend(_pems_of(m))
    return _document(pems)


async def invalidate() -> None:
    """Drop the cached document after a key is generated, rotated or retired."""
    await cache.delete(_CACHE_KEY)
