"""Health, readiness, and the capability matrix.

`/healthz`  — is this process alive?          (no dependencies, never fails slow)
`/readyz`   — can it serve traffic?           (checks postgres + redis)

The split matters: an orchestrator restarts on healthz failure but only removes
from the load balancer on readyz failure. Conflating them turns a Redis blip
into a rolling restart of the whole fleet.
"""
import asyncio

from fastapi import APIRouter, Response

from app.core import cache, db
from app.security import CurrentScope, Scope
from app.settings import settings

router = APIRouter(tags=["system"])


@router.get("/healthz", summary="Liveness — is the process alive")
async def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name, "env": settings.env}


@router.get("/readyz", summary="Readiness — can it serve traffic")
async def readyz(response: Response) -> dict:
    pg, rd = await asyncio.gather(db.ping(), cache.ping())
    ready = pg and rd
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "not_ready",
        "checks": {"postgres": pg, "redis": rd},
    }


@router.get("/v1/capabilities", summary="What every loaded connector can do")
async def capabilities() -> dict:
    """The capability matrix, derived from the code itself.

    Each entry lists the operations that connector actually implements — this
    is computed from overridden methods, so it can never claim something that
    isn't wired up.
    """
    from app.core import registry

    caps = registry.capabilities()
    return {
        "connectors": [
            {"ehr": ehr, "operations": ops, "count": len(ops)}
            for ehr, ops in caps.items()
        ],
        "total_connectors": len(caps),
    }


@router.get("/v1/capabilities/{ehr}", summary="One connector's capabilities")
async def capabilities_for(ehr: str) -> dict:
    from app.core import registry

    registry.get(ehr)  # raises capability_not_supported if unknown
    return {"ehr": ehr, "operations": registry.capabilities(ehr)[ehr]}


@router.get("/v1/members", summary="Members this key can call, with their uuids")
async def members(scope: Scope = CurrentScope) -> dict:
    """The directory a caller reads once to learn its member uuids.

    Everything after this is `/v1/members/{member_id}/...`. Credentials are
    never included; endpoints are shown resolved so an operator can confirm
    where a member points.
    """
    from app.core import registry
    from app.core.constants import display_name

    out = []
    for row in scope.member_list():
        ctx = scope.ctx(row["member_id"])
        out.append({
            "member_id": row["member_id"],
            "member_name": row["member_name"],
            # null = never validated. Set by the admin's Validate action.
            "is_healthy": row["is_healthy"],
            "health_checked_at": row["health_checked_at"],
            "connection_id": row["connection_id"],
            "connection": row["connection"],
            "ehr": row["ehr"],
            "vendor": display_name(row["ehr"]),
            "env": ctx.env,
            "identifiers": row["identifiers"],
            "base_url": ctx.base_url,
            "credentials_configured": bool(ctx.secrets.get("client_id")),
            "operations": registry.capabilities(row["ehr"])[row["ehr"]],
        })
    return {"organization": scope.org_name, "organization_id": scope.org_id,
            "count": len(out), "members": out}
