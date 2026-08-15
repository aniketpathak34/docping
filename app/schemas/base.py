"""Base classes every schema in this package derives from.

Three rules hold across the whole layer:

  * `extra="forbid"` — a typo in a request body is a 422, not a silently
    ignored field that leaves the caller wondering why nothing changed.
  * every response carries `meta`, so a payload can always be traced back to
    the member and action that produced it without consulting a log.
  * requests and responses are separate classes even when their fields match
    today. They diverge the moment a vendor adds a read-only field, and
    sharing one class makes that a breaking change instead of an additive one.
"""
import abc
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AbstractSchema(BaseModel, abc.ABC):
    """Root of every schema in this package."""

    model_config = ConfigDict(extra="forbid")

    def __str__(self) -> str:
        return self.model_dump_json()


class AbstractRequest(AbstractSchema, abc.ABC):
    """What a caller sends.

    No `meta`: the member is in the URL path and the action is the route, so
    repeating either in the body is a second source of truth.
    """


class ResponseMeta(AbstractSchema):
    """Stamped on every response. Answers "what produced this?"."""

    data_model: str = Field(..., description="Resource this describes, e.g. 'patient'")
    event_type: str = Field(..., description="read | search | create | update")
    member_id: str = Field(..., description="The practice the call ran for")
    ehr: str = Field("", description="Connector key that served it")


class SuccessResponse(AbstractSchema, abc.ABC):
    """Base for every 2xx body. Subclasses add the payload field."""

    meta: ResponseMeta


class ErrorResponse(AbstractSchema):
    """A failure a caller can act on.

    `status_code` selects the HTTP status and is stripped before the body is
    sent — it belongs in the status line, not duplicated in the payload.
    """

    status_code: int = Field(..., description="HTTP status to return")
    error_type: str = Field(..., description="Stable machine-readable code")
    error_message: str = Field(..., description="What went wrong, in plain words")


# ── transport wrappers ──────────────────────────────────────────────────
# `Envelope` is the HTTP-level shape every 2xx body is sent in. The
# `SuccessResponse` classes above are the DOMAIN shape that goes inside it.
# Keeping them apart means adding a transport-level field (a cursor, a
# deprecation notice) does not touch a single domain schema.

class SectionError(BaseModel):
    """One failed section of an otherwise-successful multi-section response.

    This is what makes a clinical summary return 6 of 7 sections instead of a
    500. Partial data with an explicit gap beats no data.
    """

    section: str
    type: str
    message: str
    retryable: bool = False


class WriteResult(BaseModel):
    """The outcome of a create or update, without echoing the whole record."""

    id: str | None = None
    created: bool = False
    updated: bool = False


class Envelope(BaseModel):
    """Every successful API response has this shape. No exceptions."""

    data: Any = None
    meta: dict[str, Any] = Field(default_factory=dict)
    partial: list[SectionError] = Field(default_factory=list)
