"""Shared FHIR R4 mapping.

Most certified EHRs speak FHIR R4, and the resources are identical across them
— a `Patient` from eClinicalWorks has the same shape as one from Epic, Cerner,
Canvas or Veradigm. Mapping it once here is what stops the next five connectors
from each carrying a thousand-line copy of the same code.

This is a plain module, not a package, so connector auto-discovery skips it.
It holds pure functions only: dict in, canonical model out. No HTTP, no auth.

Vendor deviations do NOT belong here. If eClinicalWorks puts an MRN somewhere
odd, that goes in `eclinicalworks/mapping.py` — this file stays vendor-neutral,
which is the only reason it can be shared.
"""
from app.core.canonical import Patient

# FHIR's administrative-gender value set already matches our canonical
# vocabulary, so this is a pass-through with an unknown-value guard.
_GENDERS = {"male", "female", "other", "unknown"}


def _name(resource: dict) -> tuple[str | None, str | None]:
    """Preferred (given, family) from `name[]`.

    FHIR allows several names per patient — a maiden name, a nickname. `use`
    ranks them: `official` beats `usual` beats anything else. Taking name[0]
    blindly is how a patient ends up filed under a nickname.
    """
    names = [n for n in (resource.get("name") or []) if isinstance(n, dict)]
    if not names:
        return None, None
    ranked = sorted(
        names,
        key=lambda n: {"official": 0, "usual": 1}.get(n.get("use") or "", 2),
    )
    chosen = ranked[0]
    given = (chosen.get("given") or [None])[0]
    return given, chosen.get("family")


def _telecom(resource: dict, system: str) -> str | None:
    """First contact point of a system, preferring one flagged `use=mobile`."""
    points = [t for t in (resource.get("telecom") or [])
              if isinstance(t, dict) and t.get("system") == system and t.get("value")]
    if not points:
        return None
    mobile = next((t for t in points if t.get("use") == "mobile"), None)
    return (mobile or points[0])["value"]


def _address(resource: dict) -> dict:
    """First `home` address, else the first of any kind."""
    addresses = [a for a in (resource.get("address") or []) if isinstance(a, dict)]
    if not addresses:
        return {}
    home = next((a for a in addresses if a.get("use") == "home"), None)
    return home or addresses[0]


def mrn(resource: dict) -> str | None:
    """The medical record number from `identifier[]`.

    Identified by `type.coding.code == "MR"` — the standard marker. Falling
    back to identifier[0] would happily return a social security number or an
    internal database key, so an unlabelled list yields None instead.
    """
    for ident in resource.get("identifier") or []:
        if not isinstance(ident, dict):
            continue
        for coding in ((ident.get("type") or {}).get("coding") or []):
            if (coding.get("code") or "").upper() == "MR" and ident.get("value"):
                return str(ident["value"])
    return None


def to_patient(resource: dict) -> Patient:
    """A FHIR R4 Patient resource -> the canonical Patient."""
    given, family = _name(resource)
    address = _address(resource)
    gender = (resource.get("gender") or "").lower()

    return Patient(
        id=str(resource.get("id") or ""),
        mrn=mrn(resource),
        first_name=given,
        last_name=family,
        dob=resource.get("birthDate"),
        gender=gender if gender in _GENDERS else None,
        phone=_telecom(resource, "phone"),
        email=_telecom(resource, "email"),
        address_line=(address.get("line") or [None])[0],
        city=address.get("city"),
        state=address.get("state"),
        postal_code=address.get("postalCode"),
        active=resource.get("active"),
    )


# ── Bundle handling ─────────────────────────────────────────────────────

def entries(bundle, resource_type: str | None = None) -> list[dict]:
    """Resources out of a searchset Bundle.

    `OperationOutcome` entries are dropped: servers mix warnings into the same
    Bundle as results, and mapping one produces a ghost record. A bare resource
    (not a Bundle) is accepted too, since a read returns one directly.
    """
    if not isinstance(bundle, dict):
        return []
    if bundle.get("resourceType") and bundle.get("resourceType") != "Bundle":
        return [bundle] if bundle.get("resourceType") != "OperationOutcome" else []

    out = []
    for entry in bundle.get("entry") or []:
        resource = (entry or {}).get("resource") or {}
        rtype = resource.get("resourceType")
        if rtype == "OperationOutcome" or not rtype:
            continue
        if resource_type and rtype != resource_type:
            continue
        out.append(resource)
    return out


def total(bundle) -> int | None:
    return bundle.get("total") if isinstance(bundle, dict) else None


def outcome_message(body) -> str | None:
    """Human-readable text from an OperationOutcome, when a server returns one
    with a 200 instead of an error status."""
    if not isinstance(body, dict):
        return None
    issues = body.get("issue") or []
    if body.get("resourceType") != "OperationOutcome" or not issues:
        return None
    first = issues[0]
    return (first.get("diagnostics")
            or (first.get("details") or {}).get("text")
            or first.get("code"))
