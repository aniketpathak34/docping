"""eClinicalWorks → canonical translation.

eCW is standards-compliant FHIR R4, so almost everything is inherited from
`connectors/fhir.py`. This file holds ONLY what eCW does differently — keeping
it small is the measure of how well the shared base is working.

Pure functions: dict in, canonical model out. No HTTP, no auth.
"""
from app.connectors import fhir
from app.schemas import Patient


def to_patient(resource: dict) -> Patient:
    """FHIR Patient -> canonical, plus eCW's own identifier habits.

    eCW frequently omits the `type.coding.code = "MR"` marker on the medical
    record number, which makes the strict lookup in the shared mapper return
    None. Where that happens, fall back to an identifier whose system names it
    an MRN — still deliberate, never "just take identifier[0]", which would
    happily hand back an SSN.
    """
    patient = fhir.to_patient(resource)

    if patient.mrn is None:
        patient.mrn = _mrn_by_system(resource)

    return patient


def _mrn_by_system(resource: dict) -> str | None:
    for ident in resource.get("identifier") or []:
        if not isinstance(ident, dict) or not ident.get("value"):
            continue
        system = (ident.get("system") or "").lower()
        if "mrn" in system or "medical-record" in system or "patientid" in system:
            return str(ident["value"])
    return None


# What eCW's Patient search actually accepts. Verified against the staging
# sandbox — everything outside this set is rejected with an OperationOutcome,
# so sending it optimistically turns a good query into a 400:
#
#   _count      "Unsupported query parameter(s): _count. These are not allowed."
#   family      "Does not know how to handle get operation with parameter [family]"
#   birthdate   same, when sent WITHOUT `name`
#   identifier  "Exception while invoking Patient Data Access Layer"
#   (none)      "Unable to process the requested parameters"
#
# So: `name` is required, `birthdate` may accompany it, and nothing else goes.
SUPPORTED_SEARCH = ("name", "birthdate")


def search_params(query) -> dict:
    """Canonical PatientQuery -> eCW's FHIR search parameters.

    eCW answers on the combined `name` parameter rather than `family`/`given`,
    and rejects `_count` outright, so paging is applied to the result here
    rather than pushed down to the server. `birthdate` takes ISO, which the
    canonical model already uses — no date conversion (unlike athenahealth).
    """
    params: dict[str, str] = {}

    name = " ".join(p for p in (query.first_name, query.last_name) if p).strip()
    if name:
        params["name"] = name
    if query.dob:
        params["birthdate"] = str(query.dob)[:10]
    return params
