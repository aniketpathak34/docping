"""provider.read  (FHIR calls these Practitioners)"""
from pydantic import BaseModel

from app.schemas.base import SuccessResponse
from app.schemas.common import Page


class Provider(BaseModel):
    id: str
    first_name: str | None = None
    last_name: str | None = None
    specialty: str | None = None
    npi: str | None = None
    active: bool | None = None


class ProviderReadResponse(SuccessResponse):
    providers: Page[Provider]
