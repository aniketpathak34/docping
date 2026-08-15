"""allergy.read / allergy.create"""
from pydantic import BaseModel

from app.schemas.base import AbstractRequest, SuccessResponse
from app.schemas.common import Coding, Page


class Allergy(BaseModel):
    id: str
    substance: str | None = None
    code: Coding | None = None
    reaction: str | None = None
    severity: str | None = None
    status: str | None = None
    onset: str | None = None
    recorded: str | None = None


class AllergyCreateRequest(AbstractRequest):
    substance: str
    reaction: str | None = None
    severity: str | None = None
    onset: str | None = None
    code: Coding | None = None


class AllergyReadResponse(SuccessResponse):
    allergies: Page[Allergy]
