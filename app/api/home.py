"""The public home page.

Everything on it is read from the registry at request time — vendor count,
which connectors are live, how many operations exist. A landing page with
hand-typed numbers is wrong the first time someone adds a connector, and
nobody notices for months.
"""
import pathlib

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

router = APIRouter(include_in_schema=False)

_templates = Jinja2Templates(directory=str(pathlib.Path(__file__).parent.parent / "templates"))

# Connector key -> the COMPANY, for the public page only.
#
# The system keeps `unityveradigm` and `veradigmfhir` apart because they are
# genuinely different integrations — different endpoints, different auth. A
# buyer does not care: they run Veradigm. So the marketing page collapses
# product variants into the vendor, and only here. Renaming them in
# constants.py would break the connectors.
_BRAND = {
    "unityveradigm": "Veradigm",
    "veradigmfhir":  "Veradigm",
    "kareotebra":     "Tebra",
    "kareotebrafhir": "Tebra",
    "greenwayfhir":  "Greenway Health",
    "openepic":      "Epic",
    "elationemr":    "Elation",
    "meditech":      "MEDITECH",
    "cerbo":         "Cerbo",
    "nextgen":       "NextGen",
}


# Domain -> what a caller gets back. Ordered as a clinician would ask for it,
# not alphabetically: who the patient is, then what is wrong with them.
_RETURNS = {
    "patient":     "Demographics, MRN, contact",
    "allergy":     "Substance, reaction, severity, status",
    "medication":  "Name, dose, route, frequency, prescriber",
    "condition":   "Problem list with codes and onset",
    "vital":       "Observations with value and unit",
    "encounter":   "Visit type, dates, provider, location",
    "coverage":    "Payer, plan, member id, status",
    "appointment": "Slots and booked appointments",
    "provider":    "Practitioner directory with NPI",
}
_ORDER = list(_RETURNS)


@router.get("/", response_class=HTMLResponse)
async def home(request: Request) -> HTMLResponse:
    from app.admin import HIDDEN_EHRS, ehr_mark
    from app.core import registry
    from app.core.constants import display_name, known_ehrs
    from app.core.ports import OPERATIONS

    keys = [e for e in known_ehrs() if e not in HIDDEN_EHRS]

    # One row per COMPANY. First variant seen supplies the logo; a later one
    # only fills it in if the first had none, so a brand never loses its mark
    # to whichever key happened to sort first.
    by_brand: dict[str, dict] = {}
    for key in keys:
        brand = _BRAND.get(key, display_name(key))
        mark = ehr_mark(key)
        row = by_brand.setdefault(brand, {"label": brand, "logo": "",
                                          "initials": mark["initials"]})
        if not row["logo"] and mark["logo"]:
            row["logo"] = mark["logo"]

    vendors = sorted(by_brand.values(), key=lambda v: v["label"].lower())

    by_domain: dict[str, list[str]] = {}
    for action in sorted(set(OPERATIONS.values())):
        by_domain.setdefault(action.split(".")[0], []).append(action)

    capabilities = [
        {"domain": d.title(), "actions": by_domain[d], "returns": _RETURNS.get(d, "")}
        for d in _ORDER if d in by_domain
    ]

    return _templates.TemplateResponse(request, "home.html", {
        "vendors": vendors,
        "vendor_count": len(vendors),
        "operation_count": len(OPERATIONS),
        "capabilities": capabilities,
        # A real uuid shape, so the example reads like a real call.
        "sample_member": "03a2fccb-7d58-4079-8ff9-4bc2bb1f8a9b",
    })
