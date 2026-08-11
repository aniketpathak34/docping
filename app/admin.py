"""Admin UI.

Structure follows the data, not the forms:

    EHR Connectors  →  list of registered apps
                    →  [+ New connector]   pick EHR, org, env, credentials
                    →  open one            its members, added inline

Everything about a connector lives on that connector's page.

A MEMBER is a practice/clinic on that connector. Its uuid is the id every
API call carries, so the detail page shows it prominently and copyable — that
uuid is what a caller integrates against.

Rules the forms enforce:
  * constrained fields are dropdowns, sourced from core/constants.py
  * you only see the fields YOUR EHR needs
  * credentials are app-level; a member asks only for its own identifiers
  * secrets are write-only — never listed, never rendered back
"""
import hashlib
import uuid

from sqladmin import Admin, BaseView, ModelView, expose
from sqladmin.authentication import AuthenticationBackend
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from starlette.requests import Request
from starlette.responses import RedirectResponse
from wtforms import SelectField

from app.core.constants import (
    APP_TYPE_LABELS,
    ENV_LABELS,
    app_types,
    connection_fields,
    display_name,
    envs_for,
    sandbox_samples,
    known_ehrs,
    has_endpoints,
    needs_tenant,
    needs_keypair,
    member_fields,
    split_fields,
    urls_for,
)
from app.core.db import SessionLocal, engine
from app.models import ApiKey, Connection, Job, Member, Organization
from app.settings import settings

ENV_CHOICES = [(e, ENV_LABELS.get(e, e)) for e in ("sandbox", "production")]


def _fingerprint(client_id: str | None) -> str:
    """Identifies an EHR *application* without storing its credential.

    Two connectors in one organisation with the same EHR and the same client_id
    are a mistake, and the database rejects them. Different credentials are a
    legitimate second app and are allowed. Credential-free connectors get a
    random fingerprint so any number of them can coexist.
    """
    return hashlib.sha256((client_id or uuid.uuid4().hex).encode()).hexdigest()


class AdminAuth(AuthenticationBackend):
    async def login(self, request: Request) -> bool:
        form = await request.form()
        if (form.get("username") == settings.admin_user
                and form.get("password") == settings.admin_password):
            request.session.update({"admin": True})
            return True
        return False

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool | RedirectResponse:
        return bool(request.session.get("admin"))


# ── plain model screens ─────────────────────────────────────────────────

class OrganizationAdmin(ModelView, model=Organization):
    """No environment here on purpose.

    An organisation commonly runs a sandbox connector and a production one at
    the same time during a migration, so the environment is chosen per
    connector — where the credentials that only work in one of them live.
    """

    name = "Organization"
    name_plural = "Organizations"
    icon = "fa-solid fa-building"
    column_list = [Organization.name, Organization.active, Organization.created_at]
    column_searchable_list = [Organization.name]
    form_columns = [Organization.name, Organization.active]


class ApiKeyAdmin(ModelView, model=ApiKey):
    name_plural = "API Keys"
    icon = "fa-solid fa-key"
    column_list = [ApiKey.organization, ApiKey.name, ApiKey.active,
                   ApiKey.created_at, ApiKey.last_used_at]
    can_create = False      # minted by `python -m app.cli create-key`
    form_columns = [ApiKey.name, ApiKey.active]


class JobAdmin(ModelView, model=Job):
    name_plural = "Jobs"
    icon = "fa-solid fa-list-check"
    column_list = [Job.op, Job.status, Job.attempt, Job.created_at, Job.updated_at]
    column_searchable_list = [Job.op, Job.status]
    can_create = False
    can_edit = False


# ── EHR Connectors: list / new / detail ─────────────────────────────────

class Connectors(BaseView):
    """The only screen needed for EHR setup."""

    name = "EHR Connectors"
    identity = "connectors"
    icon = "fa-solid fa-plug"

    async def _tpl(self, request: Request, template: str, **ctx):
        return await self.templates.TemplateResponse(request, template, ctx)

    # ── list ─────────────────────────────────────────────────────────────
    @expose("/connectors", methods=["GET"], identity="connectors")
    async def index(self, request: Request):
        async with SessionLocal() as s:
            conns = list((await s.execute(
                select(Connection)
                .options(selectinload(Connection.organization),
                         selectinload(Connection.members))
                .order_by(Connection.created_at.desc())
            )).scalars())
            org_count = (await s.execute(
                select(func.count()).select_from(Organization))).scalar()
        return await self._tpl(
            request, "connectors_list.html",
            connections=conns, org_count=org_count,
            deleted=request.query_params.get("deleted"),
        )

    # ── new ──────────────────────────────────────────────────────────────
    @expose("/connectors/new", methods=["GET"], identity="connector_new")
    async def new(self, request: Request):
        ehr = request.query_params.get("ehr") or ""
        app_type = request.query_params.get("app_type") or ""
        env = request.query_params.get("env") or ""

        async with SessionLocal() as s:
            orgs = list((await s.execute(
                select(Organization).order_by(Organization.name))).scalars())

        # Split the list honestly: an EHR with endpoints but no connector
        # package can be configured ahead of the code landing, but it will 501
        # until then — so say which is which rather than offering one flat list.
        from app.core import registry

        built = set(registry.names())
        usable = [e for e in known_ehrs() if has_endpoints(e)]
        ctx: dict = {
            "ready": [(e, display_name(e)) for e in usable if e in built],
            "pending": [(e, display_name(e)) for e in usable if e not in built],
            "no_endpoints": [display_name(e) for e in known_ehrs() if not has_endpoints(e)],
            "ehr": ehr, "orgs": orgs,
            "connector_built": ehr in built,
            "error": request.query_params.get("error"),
        }
        if ehr in known_ehrs():
            types = app_types(ehr)
            default_type = "system" if "system" in types else (types[0] if types else "")
            app_type = app_type if app_type in types else default_type
            envs = envs_for(ehr, app_type)
            env = env if env in envs else ("sandbox" if "sandbox" in envs else
                                           (envs[0] if envs else ""))
            resolved = {}
            if app_type and env:
                try:
                    resolved = urls_for(ehr, app_type, env)
                except Exception:
                    resolved = {}
            ctx.update({
                "vendor": display_name(ehr), "app_type": app_type, "env": env,
                "app_type_choices": [(a, APP_TYPE_LABELS.get(a, a)) for a in types],
                "env_choices": [(e, ENV_LABELS.get(e, e)) for e in envs],
                "fields": connection_fields(ehr),
                "keypair": needs_keypair(ehr),
                "resolved": resolved,
            })
        return await self._tpl(request, "connector_new.html", **ctx)

    @expose("/connectors/new", methods=["POST"], identity="connector_create")
    async def create(self, request: Request):
        form = await request.form()
        ehr = str(form.get("ehr") or "")
        org_id = str(form.get("org_id") or "")
        app_type = str(form.get("app_type") or "system")
        env = str(form.get("env") or "sandbox")
        label = str(form.get("label") or "").strip()

        base = f"/admin/connectors/new?ehr={ehr}&app_type={app_type}&env={env}"

        def fail(msg: str) -> RedirectResponse:
            return RedirectResponse(f"{base}&error={msg}", status_code=303)

        if ehr not in known_ehrs():
            return fail("Choose an EHR.")
        if not has_endpoints(ehr):
            return fail(f"{display_name(ehr)} has no endpoints in constants.py yet.")
        if not org_id:
            return fail("Choose an organization.")

        values, missing = {}, []
        for spec in connection_fields(ehr):
            value = str(form.get(spec["name"]) or "").strip()
            if not value and spec.get("required"):
                missing.append(spec["label"])
            values[spec["name"]] = value
        if missing:
            return fail("Required: " + ", ".join(missing))

        config, secrets = split_fields(ehr, values, "connection")

        # Vendors that authorise by public key get a keypair generated here.
        # Nobody types a PEM: the private half is created, encrypted and stored
        # in one step, and only the JWKS URL is ever shared.
        if needs_keypair(ehr):
            from app.core import keys

            secrets["private_key"] = keys.generate_private_pem()
            secrets["key_source"] = "generated"

        fingerprint = _fingerprint(secrets.get("client_id"))

        async with SessionLocal() as s:
            org = await s.get(Organization, org_id)
            if org is None:
                return fail("Organization not found.")

            # Reject only a TRUE duplicate: same organisation, same EHR, same
            # credentials. A second athenahealth app with different credentials
            # is a legitimate setup and is allowed.
            dupe = (await s.execute(select(Connection).where(
                Connection.organization_id == org.id,
                Connection.ehr == ehr,
                Connection.credential_fingerprint == fingerprint,
            ))).scalar_one_or_none()
            if dupe:
                return fail(
                    f"These exact {display_name(ehr)} credentials are already "
                    f"registered for {org.name} as '{dupe.label}'."
                )

            label = label or f"{display_name(ehr)} {env}"

            conn = Connection(
                organization_id=org.id, ehr=ehr, label=label,
                app_type=app_type, env=env, credential_fingerprint=fingerprint,
                auth_kind="none" if not secrets else "client_credentials",
                config=config, secrets=secrets,
                base_url_override="", auth_url_override="",
            )
            s.add(conn)
            await s.flush()
            # A vendor with no member-level fields still needs one member row,
            # because every API call names a member uuid.
            if not member_fields(ehr):
                s.add(Member(connection_id=conn.id, name=org.name,
                             config={}, secrets={}))
            await s.commit()
            new_id = str(conn.id)

        from app.api.wellknown import invalidate as invalidate_jwks
        from app.core.config_cache import invalidate_all

        await invalidate_all()
        await invalidate_jwks()
        return RedirectResponse(f"/admin/connectors/{new_id}?created=1", status_code=303)

    # ── detail (+ practices inline) ──────────────────────────────────────
    @expose("/connectors/{connection_id}", methods=["GET"], identity="connector_detail")
    async def detail(self, request: Request):
        connection_id = request.path_params["connection_id"]
        async with SessionLocal() as s:
            conn = (await s.execute(
                select(Connection).where(Connection.id == connection_id)
                .options(selectinload(Connection.organization),
                         selectinload(Connection.members))
            )).scalar_one_or_none()
            if conn is None:
                return RedirectResponse("/admin/connectors", status_code=303)
            members = sorted(conn.members, key=lambda m: m.name)
            has_credentials = bool((conn.secrets or {}).get("client_id"))

        env = "production" if conn.env == "production" else "sandbox"
        try:
            resolved = urls_for(conn.ehr, conn.app_type, env)
        except Exception:
            resolved = {}

        from app.core import keys, registry

        jwks_url = scoped_jwks_url = kid = None
        if (conn.secrets or {}).get("private_key"):
            root = str(request.base_url).rstrip("/")
            # One URL registered with every vendor. `kid` on each assertion
            # still selects the right key out of the shared document.
            jwks_url = f"{root}/all-known-jwks"
            scoped_jwks_url = f"{root}/.well-known/jwks/{conn.id}.json"
            try:
                kid = keys.thumbprint(conn.secrets["private_key"])
            except Exception:
                kid = None

        return await self._tpl(
            request, "connector_detail.html",
            jwks_url=jwks_url, scoped_jwks_url=scoped_jwks_url, kid=kid,
            rotating=bool((conn.secrets or {}).get("previous_private_key")),
            conn=conn, members=members, env=env,
            connector_built=conn.ehr in set(registry.names()),
            needs_tenant=needs_tenant(conn.ehr),
            vendor=display_name(conn.ehr), resolved=resolved,
            base_url=conn.base_url_override or resolved.get("base_url", ""),
            auth_url=conn.auth_url_override or resolved.get("auth_url", ""),
            source="override" if conn.base_url_override else "constants",
            fields=member_fields(conn.ehr),
            has_credentials=has_credentials,
            error=request.query_params.get("error"),
            created=request.query_params.get("created"),
            added=request.query_params.get("added"),
            rotated=request.query_params.get("rotated"),
            retired=request.query_params.get("retired"),
        )

    @expose("/connectors/{connection_id}/members", methods=["POST"],
            identity="connector_add_member")
    async def add_member(self, request: Request):
        connection_id = request.path_params["connection_id"]
        form = await request.form()
        base = f"/admin/connectors/{connection_id}"

        def fail(msg: str) -> RedirectResponse:
            return RedirectResponse(f"{base}?error={msg}", status_code=303)

        name = str(form.get("name") or "").strip()
        if not name:
            return fail("Member name is required.")

        async with SessionLocal() as s:
            conn = await s.get(Connection, connection_id)
            if conn is None:
                return fail("Connector not found.")

            values, missing = {}, []
            for spec in member_fields(conn.ehr):
                value = str(form.get(spec["name"]) or "").strip()
                if not value and spec.get("required"):
                    missing.append(spec["label"])
                values[spec["name"]] = value
            if missing:
                return fail("Required: " + ", ".join(missing))

            config, secrets = split_fields(conn.ehr, values, "member")

            member = Member(connection_id=conn.id, name=name,
                            config=config, secrets=secrets)
            s.add(member)
            await s.commit()
            new_id = str(member.id)

        from app.core.config_cache import invalidate_all
        await invalidate_all()
        return RedirectResponse(f"{base}?added={new_id}", status_code=303)

    @expose("/connectors/{connection_id}/members/{member_id}", methods=["GET"],
            identity="member_detail")
    async def member_detail(self, request: Request):
        from app.core import registry

        cid = request.path_params["connection_id"]
        mid = request.path_params["member_id"]
        member, ctx = await _load_ctx(cid, mid)
        if member is None:
            return RedirectResponse(f"/admin/connectors/{cid}", status_code=303)

        caps = set(registry.capabilities(ctx.ehr).get(ctx.ehr, []))
        ops = [
            {"key": k, "label": v["label"], "inputs": v["inputs"],
             "path": _OP_PATH[k]}
            for k, v in TRYOUT_OPS.items() if k in caps
        ]
        # Sandbox only. `sandbox_samples` returns {} for production, so a live
        # console is never pre-loaded with identifiers.
        samples = sandbox_samples(ctx.ehr, ctx.env)

        return await self._tpl(
            request, "member_detail.html",
            member=member, conn=member.connection,
            org=member.connection.organization, ctx=ctx,
            vendor=display_name(ctx.ehr), ops=ops, samples=samples,
            source="override" if member.connection.base_url_override else "constants",
            has_credentials=bool(ctx.secrets.get("client_id")),
        )

    @expose("/connectors/{connection_id}/members/{member_id}/validate",
            methods=["POST"], identity="member_validate")
    async def member_validate(self, request: Request):
        """Live credential + member check. Returns JSON for the status dot.

        Two separate steps, because they fail for different reasons and need
        different fixes:
          1. credentials  -> can we get a token at all?
          2. member       -> is this practice id one those credentials reach?
        """
        import time

        from starlette.responses import JSONResponse

        from app.core import registry, tokens
        from app.errors import ZError

        cid = request.path_params["connection_id"]
        mid = request.path_params["member_id"]
        member, ctx = await _load_ctx(cid, mid)
        if member is None:
            return JSONResponse({"ok": False, "steps": [], "message": "Member not found."},
                                status_code=404)

        connector = registry.get(ctx.ehr)
        steps, started = [], time.monotonic()

        async def persist(ok: bool, message: str) -> None:
            """Record the outcome on the member so it survives a page reload
            and is readable from the API."""
            from datetime import datetime, timezone as tz

            async with SessionLocal() as s2:
                row = await s2.get(Member, mid)
                if row is not None:
                    row.is_healthy = ok
                    row.health_checked_at = datetime.now(tz.utc)
                    row.health_message = None if ok else message[:500]
                    await s2.commit()
            from app.core.config_cache import invalidate_all
            await invalidate_all()

        # Bypass the cache — the point is to test the stored credentials NOW.
        await tokens.invalidate(ctx)

        try:
            await connector.check(ctx)
            steps.append({"name": "Credentials", "ok": True,
                          "detail": "Access token issued."})
        except ZError as e:
            steps.append({"name": "Credentials", "ok": False,
                          "detail": e.message, "type": e.type})
            await persist(False, e.message)
            return JSONResponse({"ok": False, "is_healthy": False, "steps": steps,
                                 "duration_ms": int((time.monotonic() - started) * 1000),
                                 "message": "Credentials rejected."})
        except Exception:
            steps.append({"name": "Credentials", "ok": False,
                          "detail": "Unexpected error.", "type": "internal"})
            await persist(False, "Unexpected error during the credential check.")
            return JSONResponse({"ok": False, "is_healthy": False, "steps": steps,
                                 "message": "Credential check failed."})

        try:
            await connector.check_member(ctx)
            steps.append({"name": "Member", "ok": True,
                          "detail": f"Practice {ctx.practice_id or '—'} reachable."})
        except ZError as e:
            steps.append({"name": "Member", "ok": False,
                          "detail": e.message, "type": e.type})
        except Exception:
            steps.append({"name": "Member", "ok": False,
                          "detail": "Unexpected error.", "type": "internal"})

        ok = all(s["ok"] for s in steps)
        await persist(ok, next((s["detail"] for s in steps if not s["ok"]), ""))
        return JSONResponse({
            "ok": ok, "is_healthy": ok, "steps": steps,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "message": "Everything checks out." if ok
                       else "Credentials are valid, but this member is not.",
        })

    @expose("/connectors/{connection_id}/members/{member_id}/tryout",
            methods=["POST"], identity="member_tryout")
    async def member_tryout(self, request: Request):
        """Run one real operation and return the canonical envelope.

        This calls the SAME connector code the API calls, so what you see here
        is what a caller gets — not a simulation.
        """
        import time

        from starlette.responses import JSONResponse

        from app.context import RequestCtx, set_ctx
        from app.core import registry
        from app.core.canonical import PatientQuery, Window
        from app.errors import ZError

        cid = request.path_params["connection_id"]
        mid = request.path_params["member_id"]
        form = await request.form()
        op = str(form.get("op") or "")

        member, ctx = await _load_ctx(cid, mid)
        if member is None or op not in TRYOUT_OPS:
            return JSONResponse({"error": "Unknown member or operation."}, status_code=400)

        set_ctx(RequestCtx())     # gives the call its own deadline budget
        connector = registry.get(ctx.ehr)
        started = time.monotonic()

        try:
            if op == "patient.search":
                page = await connector.search_patients(ctx, PatientQuery(
                    last_name=str(form.get("last_name") or "") or None,
                    first_name=str(form.get("first_name") or "") or None,
                    dob=str(form.get("dob") or "") or None,
                    limit=10,
                ))
                data = page.model_dump()
            elif op == "patient.read":
                data = (await connector.read_patient(
                    ctx, str(form.get("patient_id") or ""))).model_dump()
            else:
                from app.core.ports import SUMMARY_SECTIONS

                method = {
                    "allergy.read": "read_allergies", "medication.read": "read_medications",
                    "condition.read": "read_conditions", "vital.read": "read_vitals",
                    "encounter.read": "read_encounters", "coverage.read": "read_coverages",
                }[op]
                assert method in SUMMARY_SECTIONS.values()
                page = await getattr(connector, method)(
                    ctx, str(form.get("patient_id") or ""), Window())
                data = page.model_dump()

            return JSONResponse({
                "ok": True, "status": 200, "data": data,
                "duration_ms": int((time.monotonic() - started) * 1000),
            })
        except ZError as e:
            return JSONResponse({
                "ok": False, "status": e.status,
                "error": {"type": e.type, "message": e.message, "detail": e.detail},
                "duration_ms": int((time.monotonic() - started) * 1000),
            })
        except Exception:
            return JSONResponse({"ok": False, "status": 500,
                                 "error": {"type": "internal", "message": "Unexpected error."}})

    @expose("/connectors/{connection_id}/members/{member_id}/delete",
            methods=["POST"], identity="connector_del_member")
    async def del_member(self, request: Request):
        connection_id = request.path_params["connection_id"]
        async with SessionLocal() as s:
            member = await s.get(Member, request.path_params["member_id"])
            if member is not None:
                await s.delete(member)
                await s.commit()
        from app.core.config_cache import invalidate_all
        await invalidate_all()
        return RedirectResponse(f"/admin/connectors/{connection_id}", status_code=303)

    @expose("/connectors/{connection_id}/rotate-key", methods=["POST"],
            identity="connector_rotate_key")
    async def rotate_key(self, request: Request):
        """Mint a new signing key, keeping the old one published.

        Both keys stay in the JWKS during the overlap, so assertions signed
        with either verify while the vendor re-fetches. Dropping the old key
        immediately would 401 every call until they poll again.
        """
        from app.core import keys

        cid = request.path_params["connection_id"]
        async with SessionLocal() as s:
            conn = await s.get(Connection, cid)
            if conn is None:
                return RedirectResponse("/admin/connectors", status_code=303)
            secrets = dict(conn.secrets or {})
            if secrets.get("private_key"):
                secrets["previous_private_key"] = secrets["private_key"]
            secrets["private_key"] = keys.generate_private_pem()
            conn.secrets = secrets
            await s.commit()

        from app.api.wellknown import invalidate as invalidate_jwks
        from app.core.config_cache import invalidate_all

        await invalidate_all()
        await invalidate_jwks()
        return RedirectResponse(f"/admin/connectors/{cid}?rotated=1", status_code=303)

    @expose("/connectors/{connection_id}/retire-key", methods=["POST"],
            identity="connector_retire_key")
    async def retire_key(self, request: Request):
        """Drop the previous key once the vendor has picked up the new one."""
        cid = request.path_params["connection_id"]
        async with SessionLocal() as s:
            conn = await s.get(Connection, cid)
            if conn is not None:
                secrets = dict(conn.secrets or {})
                secrets.pop("previous_private_key", None)
                conn.secrets = secrets
                await s.commit()
        from app.api.wellknown import invalidate as invalidate_jwks
        from app.core.config_cache import invalidate_all

        await invalidate_all()
        await invalidate_jwks()
        return RedirectResponse(f"/admin/connectors/{cid}?retired=1", status_code=303)

    @expose("/connectors/{connection_id}/delete", methods=["POST"],
            identity="connector_delete")
    async def delete(self, request: Request):
        async with SessionLocal() as s:
            conn = await s.get(Connection, request.path_params["connection_id"])
            if conn is not None:
                await s.delete(conn)      # members cascade
                await s.commit()
        from app.api.wellknown import invalidate as invalidate_jwks
        from app.core.config_cache import invalidate_all

        await invalidate_all()
        # A deleted connector's key must stop being published immediately,
        # not linger until the cache TTL expires.
        await invalidate_jwks()
        return RedirectResponse("/admin/connectors?deleted=1", status_code=303)


class SigningKeys(BaseView):
    """Import or replace the private key a connector signs assertions with.

    Most people never come here: creating a JWT-assertion connector generates a
    keypair automatically. This screen is for the case where a key already
    exists — you registered a JWKS with the vendor before, or your security
    team issues keys centrally — so the existing one has to be brought in
    rather than replaced.

    A key can be attached at two levels:
      * the CONNECTOR, shared by all its members (the normal case)
      * a single MEMBER, for the rare vendor that issues per-practice
        credentials — it then overrides the connector's for that member only
    """

    name = "Signing Keys"
    identity = "signing_keys"
    icon = "fa-solid fa-key"

    async def _rows(self):
        """Every place a signing key can live, with its current state."""
        from app.core import keys as keylib

        out = []
        async with SessionLocal() as s:
            connections = (await s.execute(
                select(Connection)
                .options(selectinload(Connection.organization),
                         selectinload(Connection.members))
                .order_by(Connection.created_at)
            )).scalars().all()

            for conn in connections:
                if not needs_keypair(conn.ehr):
                    continue          # this vendor uses a shared secret
                out.append(self._row("connector", conn, conn, keylib))
                for member in sorted(conn.members, key=lambda m: m.name):
                    out.append(self._row("member", member, conn, keylib))
        return out

    @staticmethod
    def _row(level, row, conn, keylib):
        secrets = row.secrets or {}
        pem = secrets.get("private_key")
        kid = None
        if pem:
            try:
                kid = keylib.thumbprint(pem)
            except Exception:
                kid = "unreadable"
        return {
            "level": level,
            "id": str(row.id),
            "connection_id": str(conn.id),
            "name": row.name if level == "member" else (conn.label or conn.ehr),
            "org": conn.organization.name,
            "ehr": conn.ehr,
            "has_key": bool(pem),
            "kid": kid,
            "source": secrets.get("key_source"),
            "rotating": bool(secrets.get("previous_private_key")),
        }

    @expose("/signing-keys", methods=["GET"], identity="signing_keys")
    async def page(self, request: Request):
        return await self._tpl(
            request, "signing_keys.html",
            rows=await self._rows(),
            base_url=str(request.base_url).rstrip("/"),
            error=request.query_params.get("error"),
            ok=request.query_params.get("ok"),
        )

    async def _tpl(self, request: Request, template: str, **ctx):
        return await self.templates.TemplateResponse(request, template, ctx)

    @expose("/signing-keys", methods=["POST"], identity="signing_keys_import")
    async def import_key(self, request: Request):
        """Accept a PEM from a file upload or a textarea, validate, store."""
        from app.core import keys as keylib

        form = await request.form()
        target = str(form.get("target") or "")      # "connector:<id>" | "member:<id>"

        def fail(msg: str) -> RedirectResponse:
            return RedirectResponse(f"/admin/signing-keys?error={msg}", status_code=303)

        if ":" not in target:
            return fail("Choose where the key belongs.")
        level, row_id = target.split(":", 1)

        # A file wins over the textarea when both are filled, so a stray
        # leftover in the box cannot silently override the file just chosen.
        pem = ""
        upload = form.get("key_file")
        if upload is not None and getattr(upload, "filename", ""):
            raw = await upload.read()
            try:
                pem = raw.decode()
            except UnicodeDecodeError:
                return fail("That file is not text — upload the .pem, not a keystore.")
        if not pem.strip():
            pem = str(form.get("key_text") or "")
        if not pem.strip():
            return fail("Provide a key: upload a file or paste the PEM.")

        try:
            pem = keylib.validate_private_pem(pem)
        except keylib.InvalidKey as e:
            return fail(str(e))

        model = Connection if level == "connector" else Member
        async with SessionLocal() as s:
            row = await s.get(model, row_id)
            if row is None:
                return fail("That connector or member no longer exists.")

            secrets = dict(row.secrets or {})
            replaced = bool(secrets.get("private_key"))
            if replaced and str(form.get("keep_previous")) == "on":
                # Publish both while the vendor re-fetches, exactly as a
                # rotation does — otherwise every call 401s until they poll.
                secrets["previous_private_key"] = secrets["private_key"]
            secrets["private_key"] = pem
            secrets["key_source"] = "imported"
            row.secrets = secrets
            await s.commit()

        from app.api.wellknown import invalidate as invalidate_jwks
        from app.core.config_cache import invalidate_all

        await invalidate_all()
        await invalidate_jwks()
        return RedirectResponse(
            f"/admin/signing-keys?ok=Imported+key+{keylib.thumbprint(pem)[:12]}",
            status_code=303)

    @expose("/signing-keys/generate", methods=["POST"], identity="signing_keys_generate")
    async def generate(self, request: Request):
        """Mint a fresh key for a connector or member that has none."""
        from app.core import keys as keylib

        form = await request.form()
        target = str(form.get("target") or "")
        if ":" not in target:
            return RedirectResponse("/admin/signing-keys?error=Choose+a+target",
                                    status_code=303)
        level, row_id = target.split(":", 1)

        model = Connection if level == "connector" else Member
        async with SessionLocal() as s:
            row = await s.get(model, row_id)
            if row is not None:
                secrets = dict(row.secrets or {})
                if secrets.get("private_key"):
                    secrets["previous_private_key"] = secrets["private_key"]
                secrets["private_key"] = keylib.generate_private_pem()
                secrets["key_source"] = "generated"
                row.secrets = secrets
                await s.commit()

        from app.api.wellknown import invalidate as invalidate_jwks
        from app.core.config_cache import invalidate_all

        await invalidate_all()
        await invalidate_jwks()
        return RedirectResponse("/admin/signing-keys?ok=Generated+a+new+key",
                                status_code=303)

    @expose("/signing-keys/remove", methods=["POST"], identity="signing_keys_remove")
    async def remove(self, request: Request):
        """Drop a MEMBER's own key so it falls back to the connector's."""
        form = await request.form()
        target = str(form.get("target") or "")
        if not target.startswith("member:"):
            return RedirectResponse(
                "/admin/signing-keys?error=Only+a+member+key+can+be+removed;"
                "+a+connector+needs+one", status_code=303)

        async with SessionLocal() as s:
            row = await s.get(Member, target.split(":", 1)[1])
            if row is not None:
                secrets = dict(row.secrets or {})
                secrets.pop("private_key", None)
                secrets.pop("previous_private_key", None)
                secrets.pop("key_source", None)
                row.secrets = secrets
                await s.commit()

        from app.api.wellknown import invalidate as invalidate_jwks
        from app.core.config_cache import invalidate_all

        await invalidate_all()
        await invalidate_jwks()
        return RedirectResponse(
            "/admin/signing-keys?ok=Member+now+uses+its+connector%27s+key",
            status_code=303)


def mount(app) -> None:
    admin = Admin(
        app, engine,
        title="ZBridge Admin",
        authentication_backend=AdminAuth(secret_key=settings.secret_key),
        base_url="/admin",
        templates_dir="app/templates",
    )
    for view in (Connectors, SigningKeys, OrganizationAdmin, ApiKeyAdmin, JobAdmin):
        admin.add_view(view)

    # sqladmin sets `view.identity` from each @expose'd method as it registers
    # them, so a multi-route view ends up identified by whichever method was
    # processed last — here that was a route needing path params, and the nav
    # menu (which calls url_for(f"admin:{identity}") with no params) 500s.
    # Pin it back to the parameterless list route, after registration.
    Connectors.identity = "connectors"
    SigningKeys.identity = "signing_keys"


# ── member detail: validate credentials + try the API ───────────────────

# What the "try it out" console can run, and which inputs each needs. Only
# operations the connector actually implements are offered.
TRYOUT_OPS = {
    "patient.read":    {"label": "Read patient",       "inputs": ["patient_id"]},
    "patient.search":  {"label": "Search patients",    "inputs": ["last_name", "first_name", "dob"]},
    "allergy.read":    {"label": "Read allergies",     "inputs": ["patient_id"]},
    "medication.read": {"label": "Read medications",   "inputs": ["patient_id"]},
    "condition.read":  {"label": "Read conditions",    "inputs": ["patient_id"]},
    "vital.read":      {"label": "Read vitals",        "inputs": ["patient_id"]},
    "encounter.read":  {"label": "Read encounters",    "inputs": ["patient_id"]},
    "coverage.read":   {"label": "Read coverage",      "inputs": ["patient_id"]},
}

_OP_PATH = {
    "patient.read":    "/v1/members/{member_id}/patients/{patient_id}",
    "patient.search":  "/v1/members/{member_id}/patients",
    "allergy.read":    "/v1/members/{member_id}/patients/{patient_id}/allergies",
    "medication.read": "/v1/members/{member_id}/patients/{patient_id}/medications",
    "condition.read":  "/v1/members/{member_id}/patients/{patient_id}/conditions",
    "vital.read":      "/v1/members/{member_id}/patients/{patient_id}/vitals",
    "encounter.read":  "/v1/members/{member_id}/patients/{patient_id}/encounters",
    "coverage.read":   "/v1/members/{member_id}/patients/{patient_id}/coverages",
}


async def _load_ctx(connection_id: str, member_id: str):
    """Build the same ConnCtx the API builds, from ORM rows.

    Goes through `core.resolve.build_ctx`, so the admin can never validate a
    context that differs from the one a real request would use.
    """
    from app.core.crypto import encrypt
    from app.core.resolve import build_ctx

    import orjson

    async with SessionLocal() as s:
        member = (await s.execute(
            select(Member).where(Member.id == member_id)
            .options(selectinload(Member.connection).selectinload(Connection.organization))
        )).scalar_one_or_none()
        if member is None or str(member.connection_id) != str(connection_id):
            return None, None
        conn = member.connection
        org = conn.organization

        ctx = build_ctx(
            org_id=str(org.id), org_name=org.name,
            connection={
                "connection_id": str(conn.id), "ehr": conn.ehr, "label": conn.label,
                "app_type": conn.app_type, "env": conn.env,
                "base_url_override": conn.base_url_override,
                "auth_url_override": conn.auth_url_override,
                "auth_kind": conn.auth_kind, "config": conn.config or {},
                "secrets_enc": encrypt(orjson.dumps(conn.secrets or {}).decode()),
            },
            member={
                "member_id": str(member.id), "name": member.name,
                "config": member.config or {},
                "secrets_enc": encrypt(orjson.dumps(member.secrets or {}).decode()),
            },
        )
        return member, ctx
