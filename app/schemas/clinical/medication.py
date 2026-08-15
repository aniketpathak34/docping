"""medication.read"""
from pydantic import BaseModel

from app.schemas.base import SuccessResponse
from app.schemas.common import Coding, Page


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


class MedicationReadResponse(SuccessResponse):
    medications: Page[Medication]
