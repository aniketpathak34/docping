"""Test fixtures.

Tests run against the real app and the real Postgres/Redis from
docker-compose, but every EHR call goes to the credential-free `demo`
connector — so the suite is fast, hermetic, and needs no vendor sandbox.
"""
import secrets
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.crypto import hash_key
from app.core.db import Base, SessionLocal, engine
from app.main import app
from app.models import ApiKey, Connection, Member, Organization

pytest_plugins = ("pytest_asyncio",)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _schema():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    from app.core import registry

    # Always discover. `register` is re-entrant, so this is safe even when a
    # test module already imported a connector directly at collection time.
    registry.discover()
    yield
    # Tests share the dev database. Clean up after ourselves so the admin's
    # tenant dropdown does not fill with hundreds of `test-*` rows.
    from sqlalchemy import delete
    async with SessionLocal() as s:
        await s.execute(delete(Organization).where(Organization.name.like("test-%")))
        await s.commit()


async def _make_tenant(ehrs: list[str]) -> str:
    """Create a throwaway organization with the given connectors.

    Returns (api_key, {ehr: member_id}) so tests address members by uuid the
    same way a real caller does."""
    import hashlib

    plaintext = f"zbk_test_{secrets.token_urlsafe(16)}"
    async with SessionLocal() as s:
        org = Organization(name=f"test-{uuid.uuid4().hex[:8]}")
        s.add(org)
        await s.flush()
        members = {}
        for ehr in ehrs:
            conn = Connection(
                organization_id=org.id, ehr=ehr, label="test", env="sandbox",
                credential_fingerprint=hashlib.sha256(uuid.uuid4().hex.encode()).hexdigest(),
                auth_kind="none", config={}, secrets={},
            )
            s.add(conn)
            await s.flush()
            m = Member(connection_id=conn.id, name=f"{ehr} clinic",
                       config={}, secrets={})
            s.add(m)
            await s.flush()
            members[ehr] = str(m.id)
        s.add(ApiKey(organization_id=org.id, name="test", key_hash=hash_key(plaintext)))
        await s.commit()
    return plaintext, members


@pytest_asyncio.fixture
async def client():
    # raise_app_exceptions=False makes the transport behave like a real
    # server: Starlette re-raises unhandled errors AFTER the handler has built
    # the response (so the process can log them). Without this the test sees
    # the exception instead of the sanitised 500 a real caller would get.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def tenant():
    """(api_key, {ehr: member_id}) for a fresh organization."""
    return await _make_tenant(["demo"])


@pytest_asyncio.fixture
async def key(tenant):
    return tenant[0]


@pytest_asyncio.fixture
async def member_id(tenant):
    """The demo member's uuid — what every API path carries."""
    return tenant[1]["demo"]


@pytest_asyncio.fixture
async def other_key():
    """A SECOND organization — used to prove isolation."""
    return await _make_tenant(["demo"])


@pytest_asyncio.fixture
async def auth(key):
    return {"X-API-Key": key}
