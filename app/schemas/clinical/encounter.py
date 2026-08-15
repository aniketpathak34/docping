"""encounter.read"""
from pydantic import BaseModel

from app.schemas.base import SuccessResponse
from app.schemas.common import Page


class Encounter(BaseModel):
    id: str
    type: str | None = None
    status: str | None = None
    start: str | None = None
    end: str | None = None
    provider: str | None = None
    location: str | None = None
    reason: str | None = None


class EncounterReadResponse(SuccessResponse):
    encounters: Page[Encounter]
