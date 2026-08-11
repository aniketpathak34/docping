"""Building blocks shared by every other schema module.

Anything here is used by more than one of `resources`, `request` or
`response`. If something is only needed by one of them, it belongs there
instead — this file exists to prevent circular imports, not to be a
dumping ground.
"""
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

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
