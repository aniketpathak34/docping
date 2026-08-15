"""The one HTTP client. Every vendor call goes through here.

Written once so no connector can forget any of it:

  * **Connection pooling** — one keep-alive pool per process. Six calls to the
    same vendor reuse one TLS handshake instead of doing six.
  * **Deadline propagation** — a call can never outlive the request budget.
  * **Retry with full jitter** — only on retryable classes. A 400 is never
    retried; retrying a validation error just wastes the vendor's rate limit.
  * **Circuit breaker, per (ehr, tenant)** — a dead vendor fails fast instead
    of consuming the request budget of every caller behind it.
  * **Bulkhead** — a per-vendor concurrency cap, so one slow EHR cannot starve
    the others.
  * **Typed errors** — vendor HTTP status becomes a ZError subclass, so callers
    branch on meaning rather than parsing strings.

A connector calls `get()` / `post()` and gets back parsed JSON. It never sees a
session, a retry, or a status code it has to interpret.
"""
import asyncio
import logging
import random
import time
from typing import Any

import httpx

from app.context import get_ctx
from app.core import cache
from app.core.ports import ConnCtx
from app.errors import (
    NotFound,
    Timeout,
    UpstreamAuthFailed,
    UpstreamError,
    UpstreamRateLimited,
    UpstreamRejected,
    UpstreamUnavailable,
)
from app.settings import settings

log = logging.getLogger("zbridge.http")

_client: httpx.AsyncClient | None = None
_semaphores: dict[str, asyncio.Semaphore] = {}


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            limits=httpx.Limits(
                max_connections=settings.vendor_pool_size,
                max_keepalive_connections=settings.vendor_pool_size // 2,
                keepalive_expiry=30.0,
            ),
            timeout=httpx.Timeout(
                settings.vendor_timeout_ms / 1000,
                connect=settings.vendor_connect_ms / 1000,
            ),
            follow_redirects=True,
        )
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def _bulkhead(ehr: str) -> asyncio.Semaphore:
    """Per-vendor concurrency cap. The isolation guarantee between EHRs."""
    if ehr not in _semaphores:
        _semaphores[ehr] = asyncio.Semaphore(settings.vendor_max_concurrency)
    return _semaphores[ehr]


# ── circuit breaker ─────────────────────────────────────────────────────

def _breaker_key(ctx: ConnCtx) -> str:
    # Per organisation AND per vendor: one org's bad credentials must not
    # open the breaker for every other org on the same EHR.
    return f"cb:{ctx.ehr}:{ctx.org_id}"


async def _breaker_open(ctx: ConnCtx) -> bool:
    return bool(await cache.get_json(f"{_breaker_key(ctx)}:open"))


async def _record_failure(ctx: ConnCtx) -> None:
    key = _breaker_key(ctx)
    try:
        c = cache.client()
        fails = await c.incr(f"{key}:fails")
        if fails == 1:
            await c.expire(f"{key}:fails", settings.breaker_window_s)
        if fails >= settings.breaker_fail_threshold:
            await cache.set_json(f"{key}:open", True, ttl=settings.breaker_reset_s)
            log.warning("circuit OPEN ehr=%s tenant=%s after %s failures",
                        ctx.ehr, ctx.org_id, fails)
    except Exception:
        pass  # breaker bookkeeping must never break a request


async def _record_success(ctx: ConnCtx) -> None:
    await cache.delete(f"{_breaker_key(ctx)}:fails", f"{_breaker_key(ctx)}:open")


# ── status -> typed error ───────────────────────────────────────────────

def _raise_for(status: int, body: Any, url: str) -> None:
    detail = _short(body)
    if status in (401, 403):
        raise UpstreamAuthFailed(f"Vendor rejected our credentials ({status}).", detail=detail)
    if status == 404:
        raise NotFound("Not found in the EHR.", detail=detail)
    if status == 429:
        raise UpstreamRateLimited("Vendor rate limit reached.", detail=detail)
    if status in (502, 503, 504):
        raise UpstreamUnavailable(f"Vendor unavailable ({status}).", detail=detail)
    if status >= 500:
        raise UpstreamError(f"Vendor error ({status}).", detail=detail)
    if status >= 400:
        # Our request is wrong, so repeating it verbatim can only produce the
        # same answer. UpstreamRejected is deliberately NOT in _RETRYABLE —
        # raising UpstreamError here (which is) meant a single bad patient id
        # fired four identical requests at a slow vendor and burned the whole
        # request deadline.
        raise UpstreamRejected(f"Vendor rejected the request ({status}).",
                               detail=detail)


def _short(body: Any, limit: int = 300) -> str:
    text = body if isinstance(body, str) else str(body)
    return text[:limit]


_RETRYABLE = (UpstreamError, UpstreamUnavailable, UpstreamRateLimited, Timeout)


async def request(
    ctx: ConnCtx,
    method: str,
    url: str,
    *,
    params: dict | None = None,
    json: dict | None = None,
    data: dict | None = None,
    headers: dict | None = None,
    auth: tuple[str, str] | None = None,
    retries: int | None = None,
) -> Any:
    """Make one vendor call, with everything applied. Returns parsed JSON."""
    if await _breaker_open(ctx):
        raise UpstreamUnavailable(
            f"{ctx.ehr} is failing; circuit is open. Retry shortly.",
            ehr=ctx.ehr, retry_after_s=settings.breaker_reset_s,
        )

    attempts = (retries if retries is not None else settings.vendor_max_retries) + 1
    rctx = get_ctx()
    last: Exception | None = None

    async with _bulkhead(ctx.ehr):
        for attempt in range(attempts):
            # A vendor call never gets more time than the request has left.
            budget_ms = min(rctx.remaining_ms(), settings.vendor_timeout_ms)
            # Below this there is no point starting: a connect alone costs
            # more, so the attempt would fail on the clock rather than on the
            # vendor, and report a misleading few-hundred-millisecond timeout.
            floor_ms = min(settings.vendor_connect_ms, 1000)
            if budget_ms < floor_ms:
                raise Timeout(
                    f"{ctx.ehr} did not answer within the {rctx.deadline_ms}ms "
                    f"request budget (attempt {attempt + 1}).",
                    ehr=ctx.ehr, attempts=attempt + 1,
                )

            call_started = time.monotonic()
            try:
                resp = await client().request(
                    method, url, params=params, json=json, data=data,
                    headers=headers, auth=auth,
                    timeout=httpx.Timeout(budget_ms / 1000,
                                          connect=settings.vendor_connect_ms / 1000),
                )
                body = _parse(resp)
                # Recorded BEFORE the status check, so a vendor rejection is
                # captured with its body — that body is the explanation, and
                # raising first would throw it away.
                _log_call(rctx, method, url, resp.status_code, call_started,
                          json or data, body)
                if resp.status_code >= 400:
                    _raise_for(resp.status_code, body, url)

                await _record_success(ctx)
                return body

            except httpx.TimeoutException as e:
                # A timeout has no status, but that it was attempted at all is
                # the fact you need — otherwise the trace simply has a gap.
                _log_call(rctx, method, url, 0, call_started, json or data,
                          {"_timeout_ms": budget_ms})
                last = Timeout(
                    f"{ctx.ehr} did not respond in {budget_ms}ms.",
                    ehr=ctx.ehr, attempt=attempt + 1,
                )
                last.__cause__ = e
            except httpx.HTTPError as e:
                last = UpstreamUnavailable(f"Could not reach {ctx.ehr}.")
                last.__cause__ = e
            except _RETRYABLE as e:
                last = e
            # Non-retryable ZErrors (auth, 404, 4xx) propagate untouched.

            await _record_failure(ctx)

            if attempt < attempts - 1:
                # Full jitter: random(0, base * 2^n). Prevents a fleet from
                # retrying in lockstep and re-hammering a recovering vendor.
                backoff = min(2.0, 0.2 * (2 ** attempt))
                delay = random.uniform(0, backoff)
                # Stop when what is left could not fit another attempt. Without
                # this the remaining budget is spent on tries too short to
                # succeed, and the caller is told the vendor "did not respond
                # in 194ms" when it was really given ten seconds.
                if (delay * 1000) + floor_ms > rctx.remaining_ms():
                    log.info("giving up on %s: %sms left, too little to retry",
                             ctx.ehr, rctx.remaining_ms())
                    break
                log.info("retry %s/%s ehr=%s in %.0fms rid=%s",
                         attempt + 1, attempts - 1, ctx.ehr, delay * 1000, rctx.request_id)
                await asyncio.sleep(delay)

    raise last or UpstreamError(f"{ctx.ehr} call failed.")


def _log_call(rctx, method: str, url: str, status: int, started: float,
              request_body, response_body) -> None:
    """Attach one upstream call to the request context. Never raises."""
    try:
        rctx.record_vendor_call(
            method=method, url=url, status=status,
            duration_ms=int((time.monotonic() - started) * 1000),
            request_body=request_body,
            response_body=response_body,
        )
    except Exception:
        pass


def _parse(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:
        return resp.text


async def get(ctx: ConnCtx, path: str, *, params: dict | None = None,
              headers: dict | None = None, **kw) -> Any:
    url = path if path.startswith("http") else f"{ctx.base_url}{path}"
    return await request(ctx, "GET", url, params=params, headers=headers, **kw)


async def post(ctx: ConnCtx, path: str, *, json: dict | None = None,
               data: dict | None = None, headers: dict | None = None, **kw) -> Any:
    url = path if path.startswith("http") else f"{ctx.base_url}{path}"
    return await request(ctx, "POST", url, json=json, data=data, headers=headers, **kw)
