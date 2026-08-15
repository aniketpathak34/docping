"""Shapes shared across domains.

Anything used by more than one domain package lives here. If only one domain
needs it, it belongs in that domain — this file exists to break import cycles,
not to collect leftovers.
"""
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

from app.schemas.base import AbstractRequest

T = TypeVar("T")


class Coding(BaseModel):
    """A code in some vocabulary. `system` is normalised to a short label
    (ICD10, SNOMED, RxNorm, LOINC, CPT, CVX, NDC) — never a raw URL."""

    code: str | None = None
    system: str | None = None
    display: str | None = None


class Page(BaseModel, Generic[T]):
    """A slice of a collection. Returned by every read that can be long."""

    items: list[T] = Field(default_factory=list)
    next_cursor: str | None = None
    total: int | None = None


class Window(AbstractRequest):
    """A date filter. Applied server-side when the vendor supports it, and
    client-side when it does not — the caller cannot tell the difference."""

    start: str | None = None
    end: str | None = None

    def contains(self, value: str | None) -> bool:
        # Undated items are KEPT. A problem or allergy is never hidden just
        # because the vendor recorded no onset date.
        if not (self.start or self.end) or not value:
            return True
        d = str(value)[:10]
        if self.start and d < self.start[:10]:
            return False
        if self.end and d > self.end[:10]:
            return False
        return True
