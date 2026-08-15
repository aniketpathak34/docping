"""condition.read / condition.create"""
from pydantic import BaseModel

from app.schemas.base import AbstractRequest, SuccessResponse
from app.schemas.common import Coding, Page


class Condition(BaseModel):
    id: str
    name: str | None = None
    code: Coding | None = None
    category: str | None = None
    status: str | None = None
    onset: str | None = None
    recorded: str | None = None


class ConditionCreateRequest(AbstractRequest):
    name: str
    code: Coding | None = None
    category: str | None = None
    onset: str | None = None


class ConditionReadResponse(SuccessResponse):
    conditions: Page[Condition]
