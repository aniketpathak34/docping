"""vital.read / vital.create  (FHIR calls these Observations)"""
from pydantic import BaseModel

from app.schemas.base import AbstractRequest, SuccessResponse
from app.schemas.common import Coding, Page


class Vital(BaseModel):
    id: str
    name: str | None = None
    code: Coding | None = None
    value: str | None = None
    unit: str | None = None
    taken_at: str | None = None


class VitalCreateRequest(AbstractRequest):
    name: str
    value: str
    unit: str | None = None
    taken_at: str | None = None
    code: Coding | None = None


class VitalReadResponse(SuccessResponse):
    vitals: Page[Vital]
