"""Every Pydantic model in the service, and the only place they are defined.

Laid out by DOMAIN, one file per resource, the way a person looks for them:

    base.py             AbstractSchema, ResponseMeta, SuccessResponse, ErrorResponse
    common.py           Coding, Page, Window — shared across domains
    registry.py         action key -> request schema, validated pre-dispatch

    patient/            read.py  create.py  update.py
    clinical/           allergy.py  condition.py  medication.py  vital.py  encounter.py
    billing/            coverage.py
    appointments/       appointment.py
    administration/     provider.py

Import from the package, never the file:

    from app.schemas import Patient, PatientCreateRequest

One import path for callers, so the layout above stays free to change. Nothing
outside this package may declare a `BaseModel` — a model defined inside a route
handler cannot be reused, is rebuilt on every call, and buries the endpoint's
actual logic.
"""
from app.schemas.administration import Provider, ProviderReadResponse
from app.schemas.appointments import (
    Appointment,
    AppointmentCreateRequest,
    AppointmentReadResponse,
)
from app.schemas.base import (
    AbstractRequest,
    AbstractSchema,
    Envelope,
    ErrorResponse,
    ResponseMeta,
    SectionError,
    SuccessResponse,
    WriteResult,
)
from app.schemas.billing import Coverage, CoverageReadResponse
from app.schemas.clinical import (
    Allergy,
    AllergyCreateRequest,
    AllergyReadResponse,
    Condition,
    ConditionCreateRequest,
    ConditionReadResponse,
    Encounter,
    EncounterReadResponse,
    Medication,
    MedicationReadResponse,
    Vital,
    VitalCreateRequest,
    VitalReadResponse,
)
from app.schemas.common import Coding, Page, T, Window
from app.schemas.patient import (
    Patient,
    PatientCreateRequest,
    PatientCreateResponse,
    PatientQuery,
    PatientReadResponse,
    PatientSearchResponse,
    PatientUpdateRequest,
    PatientUpdateResponse,
)
from app.schemas.registry import get_write_schema, validated_actions

__all__ = [
    # base
    "AbstractRequest", "AbstractSchema", "Envelope", "ErrorResponse",
    "ResponseMeta", "SectionError", "SuccessResponse", "WriteResult",
    # common
    "Coding", "Page", "T", "Window",
    # patient
    "Patient", "PatientQuery", "PatientCreateRequest", "PatientCreateResponse",
    "PatientReadResponse", "PatientSearchResponse", "PatientUpdateRequest",
    "PatientUpdateResponse",
    # clinical
    "Allergy", "AllergyCreateRequest", "AllergyReadResponse",
    "Condition", "ConditionCreateRequest", "ConditionReadResponse",
    "Encounter", "EncounterReadResponse",
    "Medication", "MedicationReadResponse",
    "Vital", "VitalCreateRequest", "VitalReadResponse",
    # billing / scheduling / administration
    "Coverage", "CoverageReadResponse",
    "Appointment", "AppointmentCreateRequest", "AppointmentReadResponse",
    "Provider", "ProviderReadResponse",
    # registry
    "get_write_schema", "validated_actions",
]
