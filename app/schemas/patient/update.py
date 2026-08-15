"""patient.update"""
from app.schemas.base import AbstractRequest, SuccessResponse
from app.schemas.patient.read import Patient


class PatientUpdateRequest(AbstractRequest):
    """Every field optional: an update sends only what changed."""

    first_name: str | None = None
    last_name: str | None = None
    dob: str | None = None
    gender: str | None = None
    mrn: str | None = None
    phone: str | None = None
    email: str | None = None
    address_line: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None


class PatientUpdateResponse(SuccessResponse):
    patient: Patient
