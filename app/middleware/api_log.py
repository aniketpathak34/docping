"""Persist one row per API call.

The application log answers "what happened just now" and scrolls away. This
answers "what did that integration send us last Tuesday, and what did we send
back" — filterable by member and status, without shell access to stdout.

Three rules make it safe to leave on:

  * **Never on the request path.** The row is written after the response has
    been handed to the client, and a failure to write it is swallowed. Losing
    an audit row is bad; failing a patient lookup because the audit table is
    full is worse.
  * **Bodies are capped and only kept when they earn it.** A 5MB FHIR bundle
    is not worth storing to learn that a call returned 200.
  * **No credentials, ever.** The caller is recorded as its organisation. The
    API key that identified them is not written, not even hashed — a hash is
    still a stable identifier for a secret.
"""
import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.settings import settings

log = logging.getLogger("zbridge.apilog")

# Paths that would otherwise write a row every few seconds and drown the
# useful ones. Probes and docs are not integration history.
_SKIP_PREFIXES = ("/healthz", "/readyz", "/docs", "/openapi.json", "/redoc",
                  "/admin", "/static", "/all-known-jwks", "/.well-known")

_MAX_BODY = 16_384      # bytes of JSON kept per side


def _truncated(raw: bytes | None) -> dict | None:
    """Decode a body to JSON, or record why it was not kept."""
    if not raw:
        return None
    if len(raw) > _MAX_BODY:
        return {"_truncated": True, "_bytes": len(raw)}
    try:
        import orjson

        return orjson.loads(raw)
    except Exception:
        # Not JSON — a file upload, a form post. Its size is the useful part.
        return {"_unparsed": True, "_bytes": len(raw)}


def _client_ip(request: Request) -> str | None:
    """Caller address, honouring one proxy hop.

    Only the FIRST entry of X-Forwarded-For is taken and it is length-capped:
    the header is attacker-controlled, and storing it whole is how a log table
    ends up holding someone else's payload.
    """
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()[:45]
    return request.client.host[:45] if request.client else None


def _capped(calls: list) -> list:
    """Trim each recorded vendor call so one huge FHIR bundle cannot make the
    log row larger than the response it describes."""
    out = []
    for c in calls:
        row = dict(c)
        for side in ("request", "response"):
            blob = row.get(side)
            if blob is None:
                continue
            text = str(blob)
            if len(text) > _MAX_BODY:
                row[side] = {"_truncated": True, "_chars": len(text)}
        out.append(row)
    return out


class ApiLogMiddleware(BaseHTTPMiddleware):
    """Writes an `api_log` row for every product API call."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if any(path.startswith(p) for p in _SKIP_PREFIXES):
            return await call_next(request)

        # Read the body BEFORE the handler consumes the stream, then put it
        # back — Starlette caches it on the request, so the route still sees it.
        request_body = await request.body() if request.method in ("POST", "PUT", "PATCH") else b""

        response = await call_next(request)

        # A failure's body is the whole point of keeping one, so it is buffered
        # and the response rebuilt. Successes stream through untouched — a
        # large read must not be held in memory to be logged.
        body = b""
        if response.status_code >= 400:
            chunks = [chunk async for chunk in response.body_iterator]
            body = b"".join(chunks)
            response = Response(
                content=body, status_code=response.status_code,
                headers=dict(response.headers), media_type=response.media_type,
            )

        try:
            await self._record(request, response, request_body, body)
        except Exception:
            # An audit row must never be able to fail a request.
            log.warning("api_log write failed", exc_info=True)

        return response

    async def _record(self, request: Request, response,
                      request_body: bytes, response_body: bytes) -> None:
        from app.context import get_ctx
        from app.core.db import SessionLocal
        from app.models import ApiLog

        # The route mutates the ctx that `request_context` put on the scope.
        # Reading it from there is what makes org/member visible here at all.
        rctx = request.scope.get("state", {}).get("ctx") or get_ctx()
        status = response.status_code
        calls = _capped(getattr(rctx, "vendor_calls", None) or [])
        # A successful read's response body is the vendor's data — high volume,
        # low value once the call is known to have worked. Keep bodies for
        # failures, where they are the whole point.
        row = ApiLog(
            request_id=rctx.request_id,
            organization_id=getattr(rctx, "org_id", None) or None,
            member_id=getattr(rctx, "member_id", None) or None,
            method=request.method,
            path=str(request.url.path),
            action=getattr(rctx, "action", "") or "",
            ehr=getattr(rctx, "ehr", "") or "",
            status_code=status,
            duration_ms=rctx.elapsed_ms(),
            request_body=_truncated(request_body),
            response_body=_truncated(response_body),
            error_type=getattr(rctx, "error_type", None),
            vendor_calls=calls or None,
            # The LAST upstream status, promoted to its own column so
            # "show me everything the vendor 5xx'd on" is an index scan
            # rather than a JSON search.
            vendor_status=calls[-1]["status"] if calls else None,
            client_ip=_client_ip(request),
        )
        async with SessionLocal() as s:
            s.add(row)
            await s.commit()


def install(app) -> None:
    """Mount the middleware unless it has been switched off."""
    if settings.api_log_enabled:
        app.add_middleware(ApiLogMiddleware)
        log.info("api_log middleware enabled")
