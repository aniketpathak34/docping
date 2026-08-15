"""patient.create"""
from app.schemas.base import AbstractRequest, SuccessResponse
from app.schemas.patient.read import Patient


class PatientCreateRequest(AbstractRequest):
    """`id` is absent by design — the EHR assigns it."""

    first_name: str
    last_name: str
    dob: str
    gender: str | None = None
    mrn: str | None = None
    phone: str | None = None
    email: str | None = None
    address_line: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None


class PatientCreateResponse(SuccessResponse):
    patient: Patient
