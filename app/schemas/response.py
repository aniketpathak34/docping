"""What a caller GETS BACK.

Wrappers, never clinical content — the content itself comes from
`resources.py`. Every successful response is an `Envelope`, with no exceptions,
so a client writes one unwrapping path instead of one per endpoint.
"""
from typing import Any

from pydantic import BaseModel, Field


class WriteResult(BaseModel):
    """The outcome of a create or update, without echoing the whole record."""

    id: str | None = None
    created: bool = False
    updated: bool = False


class SectionError(BaseModel):
    """One failed section of an otherwise-successful multi-section response.

    This is what makes a clinical summary return 6 of 7 sections instead of a
    500. Partial data with an explicit gap beats no data.
    """

    section: str
    type: str
    message: str
    retryable: bool = False


class Envelope(BaseModel):
    """Every successful API response has this shape. No exceptions."""

    data: Any = None
    meta: dict[str, Any] = Field(default_factory=dict)
    partial: list[SectionError] = Field(default_factory=list)
