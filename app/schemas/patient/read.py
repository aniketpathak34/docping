"""patient.read / patient.search"""
from pydantic import BaseModel

from app.schemas.base import AbstractRequest, SuccessResponse
from app.schemas.common import Page


class Patient(BaseModel):
    """The canonical patient. Every connector maps its vendor's payload into
    this, and callers only ever see this.

    FLAT on purpose: nested optional objects are where mapping bugs hide.
    Every field optional except `id` — no vendor returns everything.
    """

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


class PatientQuery(AbstractRequest):
    """Demographic search. At least one field is required by most vendors —
    the connector enforces that, since which fields count differs per EHR."""

    first_name: str | None = None
    last_name: str | None = None
    dob: str | None = None
    mrn: str | None = None
    phone: str | None = None
    email: str | None = None
    limit: int = 25


class PatientReadResponse(SuccessResponse):
    patient: Patient


class PatientSearchResponse(SuccessResponse):
    patients: Page[Patient]
