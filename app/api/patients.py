"""Patient endpoints.

Every path starts with a member uuid:

    /v1/members/{member_id}/patients/{patient_id}

That one id resolves the EHR connection, the credentials, the endpoints and the
vendor's practice identifier. Note what is NOT in any signature: an
organisation id, an EHR name, a practice id, a URL. Those are derived, never
sent — so a caller cannot name another organisation's data.
"""
from fastapi import APIRouter, Path, Query

from app.context import get_ctx
from app.core import registry
from app.core.canonical import Envelope, Patient, PatientQuery
from app.security import CurrentScope, Scope

router = APIRouter(prefix="/v1/members/{member_id}", tags=["patients"])

MemberId = Path(..., description="Member uuid. Resolves the EHR connector.")


def _meta(ctx, **extra) -> dict:
    """Response metadata. Always answers 'which member was this call for?'."""
    rctx = get_ctx()
    return {"request_id": rctx.request_id, **ctx.trace(),
            "duration_ms": rctx.elapsed_ms(), **extra}


@router.get("/patients", summary="Search patients")
async def search(
    member_id: str = MemberId,
    scope: Scope = CurrentScope,
    first_name: str | None = None,
    last_name: str | None = None,
    dob: str | None = Query(None, description="ISO date, YYYY-MM-DD"),
    mrn: str | None = None,
    phone: str | None = None,
    email: str | None = None,
    limit: int = Query(25, ge=1, le=100),
) -> Envelope:
    ctx = scope.ctx(member_id)
    connector = registry.require(ctx.ehr, "patient.search")
    page = await connector.search_patients(
        ctx,
        PatientQuery(first_name=first_name, last_name=last_name, dob=dob,
                     mrn=mrn, phone=phone, email=email, limit=limit),
    )
    return Envelope(data=page.model_dump(), meta=_meta(ctx, count=len(page.items)))


@router.get("/patients/{patient_id}", summary="Read one patient")
async def read(
    patient_id: str,
    member_id: str = MemberId,
    scope: Scope = CurrentScope,
) -> Envelope:
    ctx = scope.ctx(member_id)
    connector = registry.require(ctx.ehr, "patient.read")
    patient = await connector.read_patient(ctx, patient_id)
    return Envelope(data=patient.model_dump(), meta=_meta(ctx))


@router.post("/patients", summary="Create a patient", status_code=201)
async def create(
    patient: Patient,
    member_id: str = MemberId,
    scope: Scope = CurrentScope,
) -> Envelope:
    ctx = scope.ctx(member_id)
    connector = registry.require(ctx.ehr, "patient.create")
    result = await connector.create_patient(ctx, patient)
    return Envelope(data=result.model_dump(), meta=_meta(ctx))
