"""Patient endpoints.

Every handler is four lines: resolve the scope, dispatch an action, wrap the
result. Connector selection, capability checks and body validation all happen
inside `dispatch()` — a route that had to remember them would eventually
forget one.
"""
from fastapi import APIRouter, Path, Query

from app.context import get_ctx
from app.core.dispatch import dispatch, validate_body
from app.schemas import Envelope, PatientCreateRequest, PatientQuery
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
    query = PatientQuery(first_name=first_name, last_name=last_name, dob=dob,
                         mrn=mrn, phone=phone, email=email, limit=limit)
    page = await dispatch("patient.search", ctx, query=query)
    return Envelope(data=page.model_dump(), meta=_meta(ctx, count=len(page.items)))


@router.get("/patients/{patient_id}", summary="Read one patient")
async def read(
    patient_id: str,
    member_id: str = MemberId,
    scope: Scope = CurrentScope,
) -> Envelope:
    ctx = scope.ctx(member_id)
    patient = await dispatch("patient.read", ctx, patient_id=patient_id)
    return Envelope(data=patient.model_dump(), meta=_meta(ctx))


@router.post("/patients", summary="Create a patient", status_code=201)
async def create(
    body: PatientCreateRequest,
    member_id: str = MemberId,
    scope: Scope = CurrentScope,
) -> Envelope:
    ctx = scope.ctx(member_id)
    # Re-validated through the registry rather than trusted from the signature:
    # the same rule then applies whether a body arrives here or through the
    # admin console, and there is one place to change it.
    payload = validate_body("patient.create", body)
    from app.schemas import Patient

    result = await dispatch("patient.create", ctx, patient=Patient(id="", **payload))
    return Envelope(data=result.model_dump(), meta=_meta(ctx))
