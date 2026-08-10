"""athenahealth → canonical translation.

Everything in this file is a PURE function: vendor dict in, canonical model out.
No HTTP, no auth, no state. That is what makes vendor quirks cheap to test —
every case below is a one-line unit test with no network and no fixtures.

The quirks this vendor has:
  * dates are MM/DD/YYYY, not ISO
  * `sex` is a single letter, not a vocabulary term
  * `zip`, `address1`, `patientid` — vendor field names, never leaked outward
  * phone numbers arrive as bare digits
"""
from app.core.canonical import Patient

# athena's `sex` -> the canonical vocabulary. An unknown code maps to None
# rather than a guess: a wrong gender is worse than a missing one.
SEX_TO_GENDER = {"M": "male", "F": "female", "U": "unknown", "O": "other"}


def iso_date(value: str | None) -> str | None:
    """'03/14/1988' -> '1988-03-14'.

    A malformed value is passed through unchanged rather than raising — one bad
    date must never take down a whole patient read.
    """
    if not value:
        return None
    parts = str(value).strip().split("/")
    if len(parts) != 3:
        return str(value)
    mm, dd, yyyy = parts
    if len(yyyy) != 4:
        return str(value)
    return f"{yyyy}-{mm.zfill(2)}-{dd.zfill(2)}"


def athena_date(value: str | None) -> str | None:
    """'1988-03-14' -> '03/14/1988', for outbound query parameters."""
    if not value:
        return None
    parts = str(value).strip()[:10].split("-")
    if len(parts) != 3:
        return str(value)
    yyyy, mm, dd = parts
    return f"{mm}/{dd}/{yyyy}"


def to_patient(row: dict) -> Patient:
    """One athena patient record -> the canonical Patient."""
    return Patient(
        id=str(row.get("patientid") or ""),
        mrn=str(row["patientid"]) if row.get("patientid") else None,
        first_name=row.get("firstname"),
        last_name=row.get("lastname"),
        dob=iso_date(row.get("dob")),
        gender=SEX_TO_GENDER.get((row.get("sex") or "").upper()),
        # Mobile is the number a clinic actually reaches someone on.
        phone=row.get("mobilephone") or row.get("homephone"),
        email=row.get("email"),
        address_line=row.get("address1"),
        city=row.get("city"),
        state=row.get("state"),
        postal_code=row.get("zip"),
        active=(row.get("status") or "").lower() == "active" if row.get("status") else None,
    )


def patient_rows(body) -> list[dict]:
    """Normalise athena's two response shapes into a list of records.

    A single-patient read returns a bare JSON **array**; a search returns
    `{"patients": [...], "totalcount": n}`. Callers upstream should never have
    to know that.
    """
    if isinstance(body, list):
        return body
    return (body or {}).get("patients") or []


def total_count(body) -> int | None:
    if isinstance(body, dict):
        return body.get("totalcount")
    return len(body) if isinstance(body, list) else None
