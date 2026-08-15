"""Per-request state, in a contextvar.

A contextvar is scoped to the async task handling one request. Two concurrent
requests cannot see each other's context — unlike a module-level global, which
is shared by the whole process and silently mixes tenants together.
"""
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field

from app.settings import settings


@dataclass
class RequestCtx:
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    org_id: str | None = None
    # Set once the call resolves a member, so the access log and the
    # response headers can name it.
    member_id: str | None = None
    started_at: float = field(default_factory=time.monotonic)
    deadline_ms: int = field(default_factory=lambda: settings.request_deadline_ms)

    # Which action the route dispatched, and the connector that served it.
    action: str | None = None
    ehr: str | None = None
    # Every VENDOR call made while serving this request. The single most
    # useful thing when a caller asks why their request failed: it is almost
    # never our status that explains it, it is the EHR's.
    vendor_calls: list = field(default_factory=list)

    def record_vendor_call(self, *, method: str, url: str, status: int,
                           duration_ms: int, request_body=None,
                           response_body=None) -> None:
        """Append one upstream call. Capped so a fan-out cannot grow unbounded."""
        if len(self.vendor_calls) >= 20:
            return
        self.vendor_calls.append({
            "method": method, "url": url, "status": status,
            "duration_ms": duration_ms,
            "request": request_body, "response": response_body,
        })

    def remaining_ms(self) -> int:
        """Time left in this request's budget. Vendor calls are capped by it,
        so a slow vendor can never outlive the caller's patience."""
        spent = (time.monotonic() - self.started_at) * 1000
        return max(0, int(self.deadline_ms - spent))

    def elapsed_ms(self) -> int:
        return int((time.monotonic() - self.started_at) * 1000)


_ctx: ContextVar[RequestCtx | None] = ContextVar("zbridge_ctx", default=None)


def set_ctx(ctx: RequestCtx) -> None:
    _ctx.set(ctx)


def get_ctx() -> RequestCtx:
    ctx = _ctx.get()
    if ctx is None:  # background task, or a test calling directly
        ctx = RequestCtx()
        _ctx.set(ctx)
    return ctx
