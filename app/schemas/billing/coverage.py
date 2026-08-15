"""coverage.read"""
from pydantic import BaseModel

from app.schemas.base import SuccessResponse
from app.schemas.common import Page


class Coverage(BaseModel):
    id: str
    payer: str | None = None
    plan: str | None = None
    member_id: str | None = None
    group: str | None = None
    status: str | None = None
    start: str | None = None
    end: str | None = None


class CoverageReadResponse(SuccessResponse):
    coverages: Page[Coverage]
