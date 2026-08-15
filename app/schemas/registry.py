"""Action key -> request schema, for validation BEFORE dispatch.

A malformed body is rejected at the edge, in one place, with the same error
shape for every EHR. Without this each connector discovers the problem
separately — after a token has been fetched and a vendor call attempted, and
usually as an opaque vendor 400.

Registering a schema is what makes an action validated. An action with no
entry passes through untouched, so a connector can ship before its schema
does.
"""
from app.schemas.appointments.appointment import AppointmentCreateRequest
from app.schemas.clinical.allergy import AllergyCreateRequest
from app.schemas.clinical.condition import ConditionCreateRequest
from app.schemas.clinical.vital import VitalCreateRequest
from app.schemas.patient.create import PatientCreateRequest
from app.schemas.patient.update import PatientUpdateRequest

_WRITE_SCHEMAS: dict[str, type] = {
    "patient.create": PatientCreateRequest,
    "patient.update": PatientUpdateRequest,
    "allergy.create": AllergyCreateRequest,
    "condition.create": ConditionCreateRequest,
    "vital.create": VitalCreateRequest,
    "appointment.create": AppointmentCreateRequest,
}


def get_write_schema(action: str) -> type | None:
    """The request schema for an action, or None when it has no entry."""
    return _WRITE_SCHEMAS.get(action)


def validated_actions() -> list[str]:
    """Every action whose body is checked before it reaches a connector."""
    return sorted(_WRITE_SCHEMAS)
