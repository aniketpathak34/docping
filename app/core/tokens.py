"""OAuth2 token acquisition — cached, and single-flight.

The failure this file exists to prevent: 100 concurrent requests for one tenant
all find no cached token, all call the vendor's token endpoint, and all write
back. Best case that is 100 wasted auth calls and a rate limit. Worst case —
and several EHRs behave this way — each new token invalidates the previous one,
so the 100 requests knock each other out and every one of them 401s.

The fix is a Redis `SET NX` lock: exactly one caller refreshes, the rest wait
briefly and read the fresh token from cache.

Tokens live in Redis only, keyed by connection id, with a TTL derived from the
vendor's own `expires_in` minus a safety margin. They are never written to
Postgres — a token is a cache entry, not a record.
"""
import asyncio
import logging

from app.core import cache, http
from app.core.constants import urls_for
from app.core.ports import ConnCtx
from app.errors import UpstreamAuthFailed
from app.settings import settings

log = logging.getLogger("zbridge.tokens")


def _key(ctx: ConnCtx) -> str:
    """Token cache key.

    Keyed by CONNECTION, not practice: an OAuth token belongs to the
    application, so 200 members on one athenahealth app share one token and
    one refresh. Only a vendor that issues per-practice credentials gets a
    per-member key.
    """
    if ctx.has_member_secrets and ctx.member_id:
        return f"token:{ctx.connection_id}:{ctx.member_id}"
    return f"token:{ctx.connection_id}"


async def get_token(ctx: ConnCtx) -> str:
    """Return a valid access token for this connection."""
    if ctx.auth_kind == "none":
        return ""

    cached = await cache.get_json(_key(ctx))
    if cached:
        return cached["access_token"]

    # Single-flight: one refresher, everyone else waits for its result.
    if await cache.lock(_key(ctx), ttl=15):
        try:
            return await _refresh(ctx)
        finally:
            await cache.unlock(_key(ctx))

    # Someone else is refreshing. Poll briefly rather than duplicating the call.
    for _ in range(30):                     # up to ~3s
        await asyncio.sleep(0.1)
        cached = await cache.get_json(_key(ctx))
        if cached:
            return cached["access_token"]

    # The holder died or is very slow — refresh rather than fail the request.
    return await _refresh(ctx)


async def _refresh(ctx: ConnCtx) -> str:
    client_id = ctx.secrets.get("client_id")
    client_secret = ctx.secrets.get("client_secret")
    if not (client_id and client_secret):
        raise UpstreamAuthFailed(
            f"{ctx.ehr}: client_id/client_secret are not configured for this connection.",
            ehr=ctx.ehr,
        )

    vendor = urls_for(ctx.ehr, ctx.config.get("app_type", "system"),
                      ctx.config.get("env", "sandbox"))
    style = vendor.get("auth_style", "post")
    scope = ctx.config.get("scope") or vendor.get("scope") or ""

    form: dict[str, str] = {"grant_type": "client_credentials"}
    if scope:
        form["scope"] = scope

    auth = None
    if style == "basic":
        # Athena and Epic want the pair in an HTTP Basic header, not the body.
        auth = (client_id, client_secret)
    else:
        form["client_id"] = client_id
        form["client_secret"] = client_secret

    body = await http.request(
        ctx, "POST", ctx.auth_url,
        data=form, auth=auth,
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Accept": "application/json"},
        retries=1,     # bad credentials will not become good on a retry
    )

    if not isinstance(body, dict) or not body.get("access_token"):
        raise UpstreamAuthFailed(
            f"{ctx.ehr} returned no access_token.", ehr=ctx.ehr,
        )

    token = body["access_token"]
    expires_in = int(body.get("expires_in") or 3600)
    # Refresh early by `token_skew_pct` so a request never carries a token that
    # expires mid-flight at the vendor.
    ttl = max(60, int(expires_in * (100 - settings.token_skew_pct) / 100))

    await cache.set_json(
        _key(ctx), {"access_token": token, "expires_in": expires_in}, ttl=ttl,
    )
    log.info("token refreshed ehr=%s conn=%s ttl=%ss", ctx.ehr, ctx.connection_id, ttl)
    return token


async def invalidate(ctx: ConnCtx) -> None:
    """Drop a token after a 401 so the next call re-authenticates."""
    await cache.delete(_key(ctx))


async def bearer(ctx: ConnCtx) -> dict[str, str]:
    token = await get_token(ctx)
    return {"Authorization": f"Bearer {token}"} if token else {}
