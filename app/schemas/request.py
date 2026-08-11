"""What a caller SENDS.

Query filters and search parameters only. A resource being created (a Patient,
an Allergy) uses its model from `resources.py` — the same shape it is read back
in, which is what stops a create and a read from drifting apart.
"""
from pydantic import BaseModel


class Window(BaseModel):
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


class PatientQuery(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    dob: str | None = None
    mrn: str | None = None
    phone: str | None = None
    email: str | None = None
    limit: int = 25
