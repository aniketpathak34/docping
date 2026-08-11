"""eClinicalWorks connector — the operation layer.

Thin by design: validate → api.<call>() → mapping.<translate>().

Vendor endpoints live in `api.py`, vendor shapes in `mapping.py`, shared FHIR
R4 shapes in `connectors/fhir.py`, and transport in `core/http.py`. That is why
this file is short — and it staying short is the signal that the FHIR base is
carrying its weight.

Capabilities are derived from which methods are overridden here, so eCW
advertises exactly patient.read and patient.search until more land.
"""
import logging

from app.connectors import fhir
from app.core import tokens
from app.schemas import Page, Patient, PatientQuery
from app.core.ports import ConnCtx, Connector
from app.core.registry import register
from app.errors import InvalidRequest, NotFound, UpstreamError

from . import api, mapping

log = logging.getLogger("zbridge.eclinicalworks")


@register
class ECWConnector(Connector):
    ehr = "eclinicalworks"
    display_name = "eClinicalWorks"

    async def read_patient(self, ctx: ConnCtx, patient_id: str) -> Patient:
        body = await api.get_patient(ctx, patient_id)

        # A FHIR server may answer 200 with an OperationOutcome instead of an
        # error status. Treat that as the failure it is rather than mapping an
        # empty patient.
        problem = fhir.outcome_message(body)
        if problem:
            raise UpstreamError(f"eClinicalWorks: {problem}",
                                ehr="eclinicalworks", patient_id=patient_id)

        resources = fhir.entries(body, "Patient")
        if not resources:
            raise NotFound(
                f"Patient {patient_id} not found in eClinicalWorks.",
                ehr="eclinicalworks", patient_id=patient_id, member_id=ctx.member_id,
            )
        return mapping.to_patient(resources[0])

    async def search_patients(self, ctx: ConnCtx, query: PatientQuery) -> Page[Patient]:
        params = mapping.search_params(query)

        # eCW rejects an unfiltered Patient search, and only understands
        # `name` (optionally with `birthdate`). Say what is usable rather than
        # forwarding a request the vendor answers with an opaque 400.
        if "name" not in params:
            raise InvalidRequest(
                "eClinicalWorks patient search needs a name — pass first_name "
                "and/or last_name. `dob` may be added to narrow it, but cannot "
                "be used on its own.",
                ehr="eclinicalworks", supported=list(mapping.SUPPORTED_SEARCH),
            )

        body = await api.search_patients(ctx, params)
        problem = fhir.outcome_message(body)
        if problem:
            raise UpstreamError(f"eClinicalWorks: {problem}", ehr="eclinicalworks")

        resources = fhir.entries(body, "Patient")
        # eCW forbids `_count`, so the page size is applied here. Without this
        # a broad name returns every match the practice holds.
        return Page[Patient](
            items=[mapping.to_patient(r) for r in resources[:query.limit]],
            total=fhir.total(body) or len(resources),
        )

    # ── health ───────────────────────────────────────────────────────────

    async def check(self, ctx: ConnCtx) -> bool:
        """Prove the connector's key signs an assertion the vendor accepts."""
        await tokens.get_token(ctx)
        return True

    async def check_member(self, ctx: ConnCtx) -> bool:
        """Prove this member's practice id is reachable with those credentials."""
        from app.errors import UpstreamAuthFailed

        try:
            await api.ping_practice(ctx)
        except UpstreamAuthFailed as e:
            # The token already succeeded, so this is not a credential problem
            # — it is the practice id. Say so, or an operator re-enters a key
            # that was already proven correct.
            raise InvalidRequest(
                f"Practice ID {ctx.practice_id!r} is not authorised for this "
                "eClinicalWorks application. Check the Practice ID on this member.",
                ehr="eclinicalworks", practice_id=ctx.practice_id,
                member_id=ctx.member_id,
            ) from e
        return True
