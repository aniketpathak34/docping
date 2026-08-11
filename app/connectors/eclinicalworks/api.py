"""eClinicalWorks endpoint layer.

Owns what the vendor's endpoints are and how to call them. Returns raw FHIR
JSON; knows nothing about the canonical model.

Transport — pooling, timeouts, retries, circuit breaker, deadlines — lives in
`core/http.py`. Token acquisition, including the SMART JWT client assertion eCW
requires, lives in `core/tokens.py`.

Path shape: every call is practice-scoped, the same way athenahealth's is.

    {base}/{practice_id}/Patient/{id}
    {base}/{practice_id}/Patient?name=…&birthdate=…
"""
from app.core import http, tokens
from app.core.ports import ConnCtx
from app.errors import InvalidRequest, UpstreamAuthFailed

# FHIR servers negotiate on Accept; ask for JSON explicitly rather than
# relying on the server's default, which is XML for some deployments.
_HEADERS = {"Accept": "application/fhir+json"}


def practice_id(ctx: ConnCtx) -> str:
    """The eCW practice id — a MEMBER-level fact, not a connector one.

    One eCW application serves many practices; only this identifier differs,
    so it lives on the member.
    """
    value = ctx.practice_id or ctx.config.get("practice_id")
    if not value:
        raise InvalidRequest(
            f"Member {ctx.member_name!r} has no eClinicalWorks Practice ID. "
            "Set it on the member in the admin.",
            ehr="eclinicalworks", member_id=ctx.member_id,
        )
    return str(value)


async def _get(ctx: ConnCtx, path: str, params: dict | None = None):
    """Authenticated GET against /{practice_id}{path}.

    Retries ONCE after a 401 with a fresh token: an assertion-issued token can
    expire between our cache TTL and the vendor's clock. A second 401 is a real
    credential problem and is surfaced as such.
    """
    url = f"/{practice_id(ctx)}{path}"
    headers = {**_HEADERS, **await tokens.bearer(ctx)}
    try:
        return await http.get(ctx, url, params=params, headers=headers)
    except UpstreamAuthFailed:
        await tokens.invalidate(ctx)
        headers = {**_HEADERS, **await tokens.bearer(ctx)}
        return await http.get(ctx, url, params=params, headers=headers)


# ── patients ────────────────────────────────────────────────────────────

async def get_patient(ctx: ConnCtx, patient_id: str):
    """GET /{practice_id}/Patient/{id} — one Patient resource."""
    return await _get(ctx, f"/Patient/{patient_id}")


async def search_patients(ctx: ConnCtx, params: dict):
    """GET /{practice_id}/Patient — a searchset Bundle."""
    return await _get(ctx, "/Patient", params=params)


async def ping_practice(ctx: ConnCtx):
    """Cheapest call proving the practice id works with these credentials.

    A name search that matches nothing: an empty 200 Bundle means the practice
    is reachable. It cannot be an unfiltered or `_count`-limited request —
    eCW rejects both, which would make a healthy connector look broken.
    """
    return await _get(ctx, "/Patient", params={"name": "zzzzhealthcheck"})
