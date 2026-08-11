"""The canonical clinical resources — the one data shape everybody speaks.

Every connector maps its vendor's payload INTO these models, and callers only
ever see these models. That is the entire value of the platform: a caller
writes one integration, not fourteen.

These are neither "request" nor "response" models: a Patient is what you read
back AND what you send to create one. Shapes that only ever travel one way
live in `request.py` / `response.py`.

Design rules for anything added here:
  * FLAT. Nested optional objects are where mapping bugs hide.
  * Every field optional except the id — no vendor returns everything.
  * Names are vendor-neutral. If a field name comes from one vendor's docs,
    it is the wrong name.

Changing a field here is a breaking API change. Adding one is not. Treat this
file as the most stable thing in the codebase.
"""
from typing import Literal

from pydantic import BaseModel

from app.schemas.common import Coding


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


Resource = Literal[
    "patient", "allergy", "medication", "condition",
    "vital", "encounter", "appointment", "coverage", "provider",
]
