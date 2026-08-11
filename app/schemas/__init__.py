"""Every Pydantic model in the service, and the only place they are defined.

    common.py      shared building blocks (Coding, Page)
    resources.py   the canonical clinical shapes — read AND written
    request.py     what a caller sends (filters, search parameters)
    response.py    what a caller gets back (Envelope, WriteResult, …)

Import from the package, not the file:

    from app.schemas import Envelope, Patient, PatientQuery

That keeps one import path for callers while the split above stays free to
change. Nothing outside this package may declare a `BaseModel` — a model
defined inside a route handler cannot be reused, is rebuilt on every call, and
buries the endpoint's actual logic.
"""
from app.schemas.common import Coding, Page, T
from app.schemas.request import PatientQuery, Window
from app.schemas.resources import (
    Allergy,
    Appointment,
    Condition,
    Coverage,
    Encounter,
    Medication,
    Patient,
    Provider,
    Resource,
    Vital,
)
from app.schemas.response import Envelope, SectionError, WriteResult

__all__ = [
    "Allergy", "Appointment", "Coding", "Condition", "Coverage", "Encounter",
    "Envelope", "Medication", "Page", "Patient", "PatientQuery", "Provider",
    "Resource", "SectionError", "T", "Vital", "Window", "WriteResult",
]
