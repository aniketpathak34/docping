"""Operational CLI.

    python -m app.cli initdb                 create tables
    python -m app.cli seed                   demo org + demo connection + key
    python -m app.cli create-key <org>    mint an API key (printed ONCE)
    python -m app.cli tenants                list tenants

The plaintext of an API key exists only in the output of `create-key`. It is
hashed before it reaches the database and cannot be recovered afterwards.
"""
import asyncio
import secrets
import sys

from sqlalchemy import select

from app.core.crypto import hash_key
from app.core.db import Base, SessionLocal, engine
from app.models import ApiKey, Connection, Member, Organization  # noqa: F401


async def initdb() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("✓ tables created")


async def create_key(org_name: str) -> None:
    async with SessionLocal() as s:
        org = (await s.execute(select(Organization).where(Organization.name == org_name))).scalar_one_or_none()
        if not org:
            print(f"✗ no org named {org_name!r}")
            sys.exit(1)
        plaintext = f"zbk_{secrets.token_urlsafe(32)}"
        s.add(ApiKey(organization_id=org.id, name="cli", key_hash=hash_key(plaintext)))
        await s.commit()
    print(f"✓ API key for {org_name} (shown once, store it now):\n\n  {plaintext}\n")


async def seed() -> None:
    """A working org with the credential-free `demo` connector attached, so
    the whole request path can be exercised before any vendor is configured."""
    await initdb()
    async with SessionLocal() as s:
        org = (await s.execute(select(Organization).where(Organization.name == "Demo Clinic"))).scalar_one_or_none()
        if not org:
            org = Organization(name="Demo Clinic")
            s.add(org)
            await s.flush()
            print("✓ org 'Demo Clinic'")

        exists = (await s.execute(
            select(Connection).where(Connection.organization_id == org.id, Connection.ehr == "demo")
        )).scalar_one_or_none()
        if not exists:
            import hashlib, uuid as _uuid
            conn = Connection(
                organization_id=org.id, ehr="demo", label="built-in demo EHR",
                env="sandbox",
                credential_fingerprint=hashlib.sha256(
                    _uuid.uuid4().hex.encode()).hexdigest(),
                auth_kind="none", config={}, secrets={},
            )
            s.add(conn); await s.flush()
            m = Member(connection_id=conn.id, name="Demo Clinic",
                       config={}, secrets={})
            s.add(m); await s.flush()
            print(f"✓ connector 'demo' + member {m.id}")
        await s.commit()
    await create_key("Demo Clinic")


async def organizations() -> None:
    async with SessionLocal() as s:
        rows = (await s.execute(select(Organization))).scalars().all()
        for t in rows:
            print(f"  {t.id}  {t.name:<24} {t.env:<12} active={t.active}")
        if not rows:
            print("  (none)")


async def seed_athena(point_at_stub: bool = True) -> None:
    """An Athena org, ready to call.

    Note what is NOT set here: base_url and auth_url. Those come from
    core/constants.py by (ehr, app_type, env). Only the credentials and the
    practice id are per-org, because only those are per-org facts.
    """
    await initdb()
    async with SessionLocal() as s:
        org = (await s.execute(
            select(Organization).where(Organization.name == "Athena Clinic"))).scalar_one_or_none()
        if not org:
            org = Organization(name="Athena Clinic")
            s.add(org); await s.flush()
            print("✓ org 'Athena Clinic'")

        conn = (await s.execute(select(Connection).where(
            Connection.organization_id == org.id, Connection.ehr == "athena"))).scalar_one_or_none()
        if not conn:
            import hashlib
            conn = Connection(
                organization_id=org.id, ehr="athena", label="athena preview",
                app_type="system", env="sandbox",
                credential_fingerprint=hashlib.sha256(b"athena-demo-client").hexdigest(),
                auth_kind="client_credentials",
                config={},
                # APP credentials — entered once, shared by every practice.
                secrets={"client_id": "athena-demo-client",
                         "client_secret": "athena-demo-secret"},
                # Local protocol stub. Clear these two to hit the REAL preview
                # sandbox, whose URLs come from constants.py.
                base_url_override="http://athena-stub:9000" if point_at_stub else "",
                auth_url_override="http://athena-stub:9000/oauth2/v1/token" if point_at_stub else "",
            )
            s.add(conn); await s.flush()
            print("✓ connector 'athena' (client_id + client_secret — entered ONCE)")
            # Two members on ONE application, to show the split.
            for nm, pid in (("Downtown Clinic", "195900"),
                            ("Riverside Clinic", "195901")):
                m = Member(connection_id=conn.id, name=nm,
                           config={"practice_id": pid}, secrets={})
                s.add(m); await s.flush()
                print(f"  ✓ member {m.id}  {nm}  practice_id={pid}")
        await s.commit()
    await create_key("Athena Clinic")


async def go_live() -> None:
    """Clear the overrides so Athena resolves from constants.py."""
    async with SessionLocal() as s:
        conn = (await s.execute(
            select(Connection).where(Connection.ehr == "athena"))).scalar_one_or_none()
        if conn:
            conn.base_url_override = ""
            conn.auth_url_override = ""
            await s.commit()
    from app.core.config_cache import invalidate_all
    await invalidate_all()
    print("✓ overrides cleared — athena now resolves from core/constants.py")


async def seed_ecw(point_at_stub: bool = True) -> None:
    """An eClinicalWorks connector + two members.

    Note the credential shape: a client id and a PRIVATE KEY, no secret. eCW
    authorises backend apps by public key, so the bridge signs a short-lived
    assertion instead of presenting a shared secret.
    """
    import hashlib
    import pathlib as _pl

    await initdb()
    key_path = _pl.Path("/srv/stub/keys/ecw_private.pem")
    private_key = key_path.read_text() if key_path.exists() else ""

    async with SessionLocal() as s:
        org = (await s.execute(
            select(Organization).where(Organization.name == "Athena Clinic"))).scalar_one_or_none()
        if not org:
            org = Organization(name="Athena Clinic")
            s.add(org); await s.flush()

        conn = (await s.execute(select(Connection).where(
            Connection.organization_id == org.id,
            Connection.ehr == "eclinicalworks"))).scalar_one_or_none()
        if not conn:
            conn = Connection(
                organization_id=org.id, ehr="eclinicalworks",
                label="eCW sandbox", app_type="system", env="sandbox",
                credential_fingerprint=hashlib.sha256(b"ecw-demo-client").hexdigest(),
                auth_kind="client_credentials", config={},
                secrets={"client_id": "ecw-demo-client", "private_key": private_key},
                base_url_override="http://ecw-stub:9001" if point_at_stub else "",
                auth_url_override=("http://ecw-stub:9001/oauth/oauth2/token"
                                   if point_at_stub else ""),
            )
            s.add(conn); await s.flush()
            print("✓ connector 'eclinicalworks' (client_id + private key)")
            for nm, pid in (("Westborough Family Health", "ECW-PRACTICE-1"),
                            ("Northgate Primary Care", "ECW-PRACTICE-2")):
                m = Member(connection_id=conn.id, name=nm,
                           config={"practice_id": pid}, secrets={})
                s.add(m); await s.flush()
                print(f"  ✓ member {m.id}  {nm}  practice_id={pid}")
        await s.commit()
    await create_key("Athena Clinic")


COMMANDS = {"initdb": initdb, "seed": seed, "orgs": organizations,
            "seed-ecw": seed_ecw,
            "seed-athena": seed_athena, "go-live": go_live}


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "create-key":
        if len(sys.argv) < 3:
            print("usage: python -m app.cli create-key <org name>")
            sys.exit(1)
        asyncio.run(create_key(sys.argv[2]))
    elif cmd in COMMANDS:
        asyncio.run(COMMANDS[cmd]())
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
