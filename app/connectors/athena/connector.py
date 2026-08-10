"""athenahealth connector — the operation layer.

Thin by design. Each method does three things and nothing else:

    validate  ->  api.<call>()  ->  mapping.<translate>()

Vendor endpoints live in `api.py`, vendor shapes in `mapping.py`, and transport
in `core/http.py`. If a method here grows past a few lines, the logic belongs in
one of those instead.

Capabilities are derived from which methods this class overrides — there is no
list to maintain and nothing that can drift.
"""
import logging

from app.core import tokens
from app.core.canonical import Page, Patient, PatientQuery
from app.core.ports import ConnCtx, Connector
from app.core.registry import register
from app.errors import InvalidRequest, NotFound

from . import api, mapping

log = logging.getLogger("zbridge.athena")


@register
class AthenaConnector(Connector):
    ehr = "athena"
    display_name = "athenahealth"

    async def read_patient(self, ctx: ConnCtx, patient_id: str) -> Patient:
        rows = mapping.patient_rows(await api.get_patient(ctx, patient_id))
        if not rows:
            raise NotFound(
                f"Patient {patient_id} not found in athenahealth.",
                ehr="athena", patient_id=patient_id, member_id=ctx.member_id,
            )
        return mapping.to_patient(rows[0])

    async def search_patients(self, ctx: ConnCtx, query: PatientQuery) -> Page[Patient]:
        params: dict[str, str | int] = {"limit": query.limit}
        if query.first_name:
            params["firstname"] = query.first_name
        if query.last_name:
            params["lastname"] = query.last_name
        if query.dob:
            params["dob"] = mapping.athena_date(query.dob)
        if query.email:
            params["email"] = query.email
        if query.phone:
            params["anyphone"] = query.phone

        # athena rejects an unfiltered patient list. Say so plainly rather than
        # forwarding the call and relaying the vendor's opaque 400.
        if len(params) == 1:
            raise InvalidRequest(
                "athenahealth patient search needs at least one of: "
                "first_name, last_name, dob, email, phone.",
                ehr="athena",
            )

        body = await api.search_patients(ctx, params)
        return Page[Patient](
            items=[mapping.to_patient(r) for r in mapping.patient_rows(body)],
            total=mapping.total_count(body),
        )

    async def check(self, ctx: ConnCtx) -> bool:
        """Prove the connector's credentials really authenticate."""
        await tokens.get_token(ctx)
        return True

    async def check_member(self, ctx: ConnCtx) -> bool:
        """Prove this member's practice id is one the credentials can reach.

        A 403 here is NOT a credential problem — the token was already issued
        successfully. It means athenahealth does not associate this practice id
        with this application, so say that instead of relaying "credentials
        rejected", which sends an operator to fix the wrong field.
        """
        from app.errors import InvalidRequest, UpstreamAuthFailed

        try:
            await api.ping_practice(ctx)
        except UpstreamAuthFailed as e:
            raise InvalidRequest(
                f"Practice ID {ctx.practice_id!r} is not authorised for this "
                "athenahealth application. Check the Practice ID on this member.",
                ehr="athena", practice_id=ctx.practice_id, member_id=ctx.member_id,
            ) from e
        return True
