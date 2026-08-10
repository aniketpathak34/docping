"""The canonical contract — the one data shape everybody speaks.

Every connector maps its vendor's payload INTO these models, and callers only
ever see these models. That is the entire value of the platform: a caller
writes one integration, not fourteen.

Design rules for anything added here:
  * FLAT. Nested optional objects are where mapping bugs hide.
  * Every field optional except the id — no vendor returns everything.
  * `raw` is never populated by default; opt in per-request for debugging.
  * Names are vendor-neutral. If a field name comes from one vendor's docs,
    it is the wrong name.

Changing a field here is a breaking API change. Adding one is not. Treat this
file as the most stable thing in the codebase.
"""
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class Coding(BaseModel):
    """A code in some vocabulary. `system` is normalised to a short label
    (ICD10, SNOMED, RxNorm, LOINC, CPT, CVX, NDC) — never a raw URL."""

    code: str | None = None
    system: str | None = None
    display: str | None = None


class Patient(BaseModel):
    id: str
    mrn: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    dob: str | None = None                    # ISO date
    gender: str | None = None
    phone: str | None = None
    email: str | None = None
    address_line: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    active: bool | None = None


class Allergy(BaseModel):
    id: str
    substance: str | None = None
    code: Coding | None = None
    reaction: str | None = None
    severity: str | None = None
    status: str | None = None
    onset: str | None = None
    recorded: str | None = None


class Medication(BaseModel):
    id: str
    name: str | None = None
    code: Coding | None = None
    dose: str | None = None
    unit: str | None = None
    route: str | None = None
    frequency: str | None = None
    status: str | None = None
    start: str | None = None
    end: str | None = None
    prescriber: str | None = None


class Condition(BaseModel):
    id: str
    name: str | None = None
    code: Coding | None = None
    category: str | None = None
    status: str | None = None
    onset: str | None = None
    recorded: str | None = None


class Vital(BaseModel):
    id: str
    name: str | None = None
    code: Coding | None = None
    value: str | None = None
    unit: str | None = None
    taken_at: str | None = None


class Encounter(BaseModel):
    id: str
    type: str | None = None
    status: str | None = None
    start: str | None = None
    end: str | None = None
    provider: str | None = None
    location: str | None = None
    reason: str | None = None


class Appointment(BaseModel):
    id: str
    start: str | None = None
    end: str | None = None
    status: str | None = None
    type: str | None = None
    patient_id: str | None = None
    provider_id: str | None = None
    location: str | None = None


class Coverage(BaseModel):
    id: str
    payer: str | None = None
    plan: str | None = None
    member_id: str | None = None
    group: str | None = None
    status: str | None = None
    start: str | None = None
    end: str | None = None


class Provider(BaseModel):
    id: str
    first_name: str | None = None
    last_name: str | None = None
    specialty: str | None = None
    npi: str | None = None
    active: bool | None = None


# ── envelopes ───────────────────────────────────────────────────────────

class Page(BaseModel, Generic[T]):
    items: list[T] = Field(default_factory=list)
    next_cursor: str | None = None
    total: int | None = None


class WriteResult(BaseModel):
    id: str | None = None
    created: bool = False
    updated: bool = False


class SectionError(BaseModel):
    """One failed section of an otherwise-successful multi-section response.

    This is what makes a clinical summary return 6 of 7 sections instead of a
    500. Partial data with an explicit gap beats no data.
    """

    section: str
    type: str
    message: str
    retryable: bool = False


class Window(BaseModel):
    """A date filter. Applied server-side when the vendor supports it, and
    client-side when it does not — the caller cannot tell the difference."""

    start: str | None = None
    end: str | None = None

    def contains(self, value: str | None) -> bool:
        # Undated items are KEPT. A problem or allergy is never hidden just
        # because the vendor recorded no onset date.
        if not (self.start or self.end) or not value:
            return True
        d = str(value)[:10]
        if self.start and d < self.start[:10]:
            return False
        if self.end and d > self.end[:10]:
            return False
        return True


class PatientQuery(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    dob: str | None = None
    mrn: str | None = None
    phone: str | None = None
    email: str | None = None
    limit: int = 25


Resource = Literal[
    "patient", "allergy", "medication", "condition",
    "vital", "encounter", "appointment", "coverage", "provider",
]


class Envelope(BaseModel):
    """Every successful API response has this shape. No exceptions."""

    data: Any = None
    meta: dict[str, Any] = Field(default_factory=dict)
    partial: list[SectionError] = Field(default_factory=list)
