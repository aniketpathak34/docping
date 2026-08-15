"""ZBridge — application entrypoint.

Everything this file does:
  1. open the connection pools on startup, close them on shutdown
  2. give every request an id + a deadline
  3. turn typed errors into typed HTTP responses
  4. mount the routers

It contains no business logic, and it should stay that way.
"""
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import ORJSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

# Created at import so a fresh checkout with no logos still boots — StaticFiles
# refuses to mount a directory that is not there.
_STATIC_DIR = Path(__file__).parent / "static"
(_STATIC_DIR / "ehr").mkdir(parents=True, exist_ok=True)

from app.api import clinical, home, patients, system, wellknown
from app.middleware import api_log
from app.context import RequestCtx, set_ctx
from app.core import cache, db, http as vendor_http, registry
from app import admin as admin_ui
from app.errors import ZError
from app.settings import settings

logging.basicConfig(
    level=logging.INFO,
    format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)
log = logging.getLogger("zbridge")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info("zbridge starting env=%s", settings.env)
    from app.core.db import Base
    import app.models  # noqa: F401  — registers the tables on Base.metadata

    if settings.auto_create_schema:
        # Local convenience only. It creates missing TABLES and never alters an
        # existing one, so a new column added to a model simply will not appear
        # — which is why anything deployed runs `alembic upgrade head` instead.
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        log.info("schema ready (create_all)")
    else:
        log.info("schema managed by alembic — run `alembic upgrade head` to deploy")
    registry.discover()   # import every folder under app/connectors/

    # Keys created before `signing_key` existed live in an encrypted blob on
    # their connection. Moving them is idempotent and must happen before the
    # JWKS endpoint serves a request, or a vendor briefly sees an empty set.
    try:
        from app.core import signing

        await signing.migrate_from_secrets()
    except Exception:
        log.warning("signing key migration skipped", exc_info=True)
    yield
    await vendor_http.close()
    await cache.close()
    await db.dispose()
    log.info("zbridge stopped")


app = FastAPI(
    title="ZBridge",
    version="0.1.0",
    description="EHR integration platform. One service, pluggable connectors.",
    default_response_class=ORJSONResponse,
    lifespan=lifespan,
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """One id and one deadline per request. Both travel down to vendor calls."""
    # An inbound id is honoured so traces span services, but it is sanitised
    # first — an unchecked header value ends up in every log line, which is a
    # log-forging vector.
    inbound = (request.headers.get("x-request-id") or "")[:64]
    safe = "".join(c for c in inbound if c.isalnum() or c in "-_")
    ctx = RequestCtx(request_id=safe) if safe else RequestCtx()
    set_ctx(ctx)
    # Also hang it on the ASGI scope. Middleware layers each run in their own
    # task, so a contextvar set here is NOT visible to an outer layer — but
    # every layer shares one scope, so the object reference is.
    request.state.ctx = ctx

    started = time.monotonic()
    response = await call_next(request)
    took = int((time.monotonic() - started) * 1000)

    response.headers["x-request-id"] = ctx.request_id
    response.headers["x-response-time-ms"] = str(took)
    # Structured, PHI-free. Path only — never query strings or bodies.
    # org/member ids are included so any call can be traced to the member
    # it ran for without ever logging clinical data.
    log.info(
        '%s %s -> %s in %sms rid=%s org=%s member=%s',
        request.method, request.url.path, response.status_code, took,
        ctx.request_id, ctx.org_id or "-", ctx.member_id or "-",
    )
    if ctx.member_id:
        response.headers["x-member-id"] = ctx.member_id
    return response


@app.exception_handler(ZError)
async def zerror_handler(request: Request, exc: ZError) -> ORJSONResponse:
    from app.context import get_ctx

    return ORJSONResponse(status_code=exc.status, content=exc.body(get_ctx().request_id))


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception) -> ORJSONResponse:
    """Nothing internal leaks. The detail goes to the log, the caller gets an id."""
    from app.context import get_ctx

    ctx = get_ctx()
    log.exception("unhandled rid=%s path=%s", ctx.request_id, request.url.path)
    return ORJSONResponse(
        status_code=500,
        content={
            "error": {
                "type": "internal",
                "message": "Internal error.",
                "retryable": True,
                "request_id": ctx.request_id,
            }
        },
    )


app.add_middleware(SessionMiddleware, secret_key=settings.secret_key)

# Mounted after the session middleware so it sees the final status code, and
# before the routers so every product call passes through it.
api_log.install(app)

app.include_router(home.router)
app.include_router(system.router)
app.include_router(wellknown.router)
app.include_router(patients.router)
app.include_router(clinical.router)
admin_ui.mount(app)

# Admin-only assets — EHR logos. Served rather than inlined so a vendor logo is
# a file you drop in, not a template edit. Excluded from the schema: this is
# not part of the product API.
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


# `/` is the marketing home page, served by app/api/home.py. The old JSON
# index moved here so a machine probing the root still gets something useful.
@app.get("/index.json", include_in_schema=False)
async def root() -> dict:
    return {"service": "zbridge", "docs": "/docs", "health": "/healthz"}
