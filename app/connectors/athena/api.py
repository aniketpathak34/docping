"""athenahealth endpoint layer — the equivalent of Ziva's `categories/`.

This file owns ONE thing: what the vendor's endpoints are and how to call them.
It knows paths, query parameters and auth handling. It knows nothing about the
canonical model, and returns raw vendor JSON.

Transport concerns — pooling, timeouts, retries, the circuit breaker, deadline
propagation — all live in `core/http.py`, so nothing here re-implements them.

Path shape: every athena call is prefixed by the practice id.

    /v1/{practiceid}/patients/{patientid}
    /v1/{practiceid}/patients?firstname=…&lastname=…
"""
from app.core import http, tokens
from app.core.ports import ConnCtx
from app.errors import InvalidRequest, UpstreamAuthFailed


def practice_id(ctx: ConnCtx) -> str:
    """The athenaNet practice id — a MEMBER-level fact, not app-level.

    It comes from the member row, so one athenahealth application can serve any
    number of practices without re-entering credentials.
    """
    value = ctx.practice_id or ctx.config.get("practice_id")
    if not value:
        raise InvalidRequest(
            f"Member {ctx.member_name!r} has no athenahealth Practice ID. "
            "Set it on the member in the admin.",
            ehr="athena", member_id=ctx.member_id,
        )
    return str(value)


async def _get(ctx: ConnCtx, path: str, params: dict | None = None):
    """Authenticated GET against /v1/{practiceid}{path}.

    Retries ONCE after a 401 with a fresh token: a token can expire between our
    cache TTL and the vendor's clock. A second 401 is a real credential problem
    and is surfaced as such rather than retried forever.
    """
    url = f"/v1/{practice_id(ctx)}{path}"
    try:
        return await http.get(ctx, url, params=params, headers=await tokens.bearer(ctx))
    except UpstreamAuthFailed:
        await tokens.invalidate(ctx)
        return await http.get(ctx, url, params=params, headers=await tokens.bearer(ctx))


# ── patients ────────────────────────────────────────────────────────────

async def get_patient(ctx: ConnCtx, patient_id: str):
    """GET /v1/{practiceid}/patients/{patientid} — returns a JSON array."""
    return await _get(ctx, f"/patients/{patient_id}")


async def search_patients(ctx: ConnCtx, params: dict):
    """GET /v1/{practiceid}/patients — returns {"patients": [...], "totalcount": n}."""
    return await _get(ctx, "/patients", params=params)


async def ping_practice(ctx: ConnCtx):
    """Cheapest call that proves the practice id is valid for these credentials.

    A search bounded to one row: 200 (even empty) means the practice is
    authorised; 403 means the credentials are fine but this practice is not
    theirs — a different problem with a different fix.
    """
    return await _get(ctx, "/patients", params={"lastname": "zzzzcheck", "limit": 1})
