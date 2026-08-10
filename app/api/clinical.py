"""Clinical data — the hot path.

The clinical summary is the endpoint everything else is judged by. Two
properties matter and both are implemented here:

  1. **Parallel, not serial.** Sections are fetched with `asyncio.gather`, so
     wall time is the SLOWEST section, not the sum of all of them. Six sections
     at 400ms each is 400ms, not 2.4 seconds.

  2. **Partial success.** One failing section returns a `partial[]` entry; the
     other five still return their data. A caller gets the allergy list even
     when the vendor's coverage endpoint is throwing 503s.
"""
import asyncio

from fastapi import APIRouter, Path, Query

from app.context import get_ctx
from app.core import registry
from app.core.canonical import Envelope, SectionError, Window
from app.core.ports import SUMMARY_SECTIONS
from app.errors import InvalidRequest, ZError
from app.security import CurrentScope, Scope

router = APIRouter(prefix="/v1/members/{member_id}/patients/{patient_id}",
                   tags=["clinical"])

MemberId = Path(..., description="Member uuid. Resolves the EHR connector.")

_SECTION_CAPS = {
    "allergies": "allergy.read",
    "medications": "medication.read",
    "conditions": "condition.read",
    "vitals": "vital.read",
    "encounters": "encounter.read",
    "coverages": "coverage.read",
}


async def _one_section(connector, ctx, section: str, patient_id: str, window: Window):
    """Fetch one section. Returns (name, data, error) — never raises.

    Isolation is the whole point: a failure here is scoped to its own section.
    """
    method = SUMMARY_SECTIONS[section]
    if not registry.supports(ctx.ehr, _SECTION_CAPS[section]):
        return section, None, SectionError(
            section=section, type="capability_not_supported",
            message=f"{ctx.ehr} does not expose {section}.",
        )
    try:
        page = await getattr(connector, method)(ctx, patient_id, window)
        return section, [i.model_dump() for i in page.items], None
    except ZError as e:
        return section, None, SectionError(
            section=section, type=e.type, message=e.message, retryable=e.retryable,
        )
    except Exception:
        # Never leak an internal message into a caller-visible response.
        return section, None, SectionError(
            section=section, type="internal",
            message="Section failed.", retryable=True,
        )


@router.get("/clinical-summary", summary="Multi-section clinical summary (parallel)")
async def clinical_summary(
    patient_id: str,
    member_id: str = MemberId,
    scope: Scope = CurrentScope,
    include: str = Query(
        "allergies,medications,conditions,vitals,encounters,coverages",
        description="Comma-separated sections. Unsupported ones return in `partial`.",
    ),
    start: str | None = Query(None, description="ISO date lower bound"),
    end: str | None = Query(None, description="ISO date upper bound"),
) -> Envelope:
    ctx = scope.ctx(member_id)
    connector = registry.get(ctx.ehr)
    window = Window(start=start, end=end)

    wanted = [s.strip() for s in include.split(",") if s.strip()]
    unknown = [s for s in wanted if s not in SUMMARY_SECTIONS]
    if unknown:
        raise InvalidRequest(
            f"Unknown section(s): {', '.join(unknown)}",
            supported=sorted(SUMMARY_SECTIONS),
        )

    # ── the fan-out. Every section starts at once. ──────────────────────
    results = await asyncio.gather(
        *(_one_section(connector, ctx, s, patient_id, window) for s in wanted)
    )

    data, partial = {}, []
    for section, items, error in results:
        if error:
            partial.append(error)
        else:
            data[section] = items

    rctx = get_ctx()
    return Envelope(
        data=data,
        partial=partial,
        meta={
            "request_id": rctx.request_id,
            **ctx.trace(),
            "patient_id": patient_id,
            "sections_requested": len(wanted),
            "sections_returned": len(data),
            "duration_ms": rctx.elapsed_ms(),
            "degraded": bool(partial),
        },
    )


# ── individual sections, for callers that want just one ────────────────

def _section_route(path: str, section: str, summary: str):
    @router.get(path, name=f"read_{section}", summary=summary)
    async def handler(  # noqa: ANN202
        patient_id: str,
        member_id: str = MemberId,
        scope: Scope = CurrentScope,
        start: str | None = None,
        end: str | None = None,
    ) -> Envelope:
        ctx = scope.ctx(member_id)
        connector = registry.require(ctx.ehr, _SECTION_CAPS[section])
        page = await getattr(connector, SUMMARY_SECTIONS[section])(
            ctx, patient_id, Window(start=start, end=end)
        )
        rctx = get_ctx()
        return Envelope(
            data=page.model_dump(),
            meta={"request_id": rctx.request_id, **ctx.trace(),
                  "count": len(page.items), "duration_ms": rctx.elapsed_ms()},
        )

    return handler


_section_route("/allergies", "allergies", "Read allergies")
_section_route("/medications", "medications", "Read medications")
_section_route("/conditions", "conditions", "Read conditions / problem list")
_section_route("/vitals", "vitals", "Read vitals")
_section_route("/encounters", "encounters", "Read encounters")
_section_route("/coverages", "coverages", "Read insurance coverage")
