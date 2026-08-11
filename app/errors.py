"""Typed errors. A caller can branch on `type`; `str(e)` never escapes.

Every failure in the system is one of these. If you find yourself wanting a new
one, add it here — do not raise a bare Exception and let it become a 500.
"""
from typing import Any


class ZError(Exception):
    """Base. Carries everything the HTTP layer needs to render a response."""

    type: str = "internal"
    status: int = 500
    retryable: bool = False

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail

    def body(self, request_id: str | None = None) -> dict[str, Any]:
        return {
            "error": {
                "type": self.type,
                "message": self.message,
                "retryable": self.retryable,
                "request_id": request_id,
                **({"detail": self.detail} if self.detail else {}),
            }
        }


# ── caller's fault (4xx) — never retried ───────────────────────────────
class InvalidRequest(ZError):
    type, status = "invalid_request", 400


class Unauthorized(ZError):
    type, status = "unauthorized", 401


class Forbidden(ZError):
    type, status = "forbidden", 403


class NotFound(ZError):
    type, status = "not_found", 404


class Conflict(ZError):
    type, status = "conflict", 409


class NotSupported(ZError):
    """This EHR cannot do this operation. Answered without calling the vendor."""

    type, status = "capability_not_supported", 501


# ── vendor's fault (5xx) — retried by core/http.py ─────────────────────
class UpstreamError(ZError):
    """The vendor failed on its side (5xx). Worth retrying."""

    type, status, retryable = "upstream_error", 502, True


class UpstreamRejected(ZError):
    """The vendor understood us and said no (4xx).

    Separate from UpstreamError on purpose: our request is wrong, so repeating
    it verbatim can only produce the same answer. Retrying one of these burns
    the caller's deadline and hits the vendor's rate limit for nothing.
    """

    type, status, retryable = "upstream_rejected", 502, False


class UpstreamUnavailable(ZError):
    """Vendor down, or our circuit breaker is open."""

    type, status, retryable = "upstream_unavailable", 503, True


class UpstreamRateLimited(ZError):
    type, status, retryable = "upstream_rate_limited", 429, True


class UpstreamAuthFailed(ZError):
    """Credentials rejected. Retrying will not help — a human must fix it."""

    type, status, retryable = "upstream_auth_failed", 502, False


class Timeout(ZError):
    type, status, retryable = "timeout", 504, True
