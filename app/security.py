"""Authentication, scoping, and the one identifier every call carries.

Two rules:

  1. The ORGANISATION comes from the API key. Never from a body, path, or
     header. Cross-org access is unrepresentable, not merely checked.

  2. Inside that organisation, every call names ONE `member_id` (a uuid).
     From it the bridge derives the connection, the credentials, the endpoints
     and the vendor's practice identifier. A caller never sends a URL, a
     client_id, an EHR name, or a practice id.

A member id that is not in the caller's own bundle is a 404 with the valid
list — it can never reach another organisation's data, because the bundle only
ever contains the caller's own members.
"""
from dataclasses import dataclass

from fastapi import Depends, Header

from app.context import get_ctx
from app.core.config_cache import resolve
from app.core.resolve import build_ctx
from app.core.ports import ConnCtx
from app.errors import NotFound, Unauthorized


@dataclass(slots=True)
class Scope:
    """One authenticated caller, bound to exactly one organisation."""

    org_id: str
    org_name: str
    members: dict[str, dict]        # member_id -> member (connection folded in)

    def ctx(self, member_id: str) -> ConnCtx:
        """The only resolution step in the system: uuid -> everything.

        A dict lookup, then some field assembly. No query, no join, no branch
        on EHR name.
        """
        row = self.members.get(str(member_id))
        if row is None:
            raise NotFound(
                f"No member {member_id} in this organization.",
                organization=self.org_name,
                available=[
                    {"member_id": mid, "name": m["name"], "ehr": m["connection"]["ehr"]}
                    for mid, m in self.members.items()
                ],
            )

        get_ctx().member_id = row["member_id"]

        # Assembly lives in core.resolve so the admin path builds an identical
        # context from ORM rows — one implementation, no drift.
        return build_ctx(
            org_id=self.org_id, org_name=self.org_name,
            connection=row["connection"], member=row,
        )

    def member_list(self) -> list[dict]:
        return [
            {
                "member_id": mid,
                "member_name": m["name"],
                "is_healthy": m.get("is_healthy"),
                "health_checked_at": m.get("health_checked_at"),
                "env": m["connection"].get("env", "sandbox"),
                "ehr": m["connection"]["ehr"],
                "connection_id": m["connection"]["connection_id"],
                "connection": m["connection"]["label"],
                "identifiers": m["config"],
            }
            for mid, m in sorted(self.members.items(), key=lambda kv: kv[1]["name"])
        ]


def _extract(authorization: str | None, x_api_key: str | None) -> str:
    if x_api_key:
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    raise Unauthorized("Provide an API key via `Authorization: Bearer …` or `X-API-Key`.")


async def scope(
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
) -> Scope:
    """FastAPI dependency. Attach to every route that reaches an EHR."""
    api_key = _extract(authorization, x_api_key)
    bundle = await resolve(api_key)
    if not bundle:
        # Deliberately identical message for unknown / inactive / wrong keys —
        # a caller must not be able to probe which organisations exist.
        raise Unauthorized("Invalid or inactive API key.")

    get_ctx().org_id = bundle["org_id"]
    return Scope(
        org_id=bundle["org_id"],
        org_name=bundle["org_name"],
        members=bundle["members"],
    )


CurrentScope = Depends(scope)
