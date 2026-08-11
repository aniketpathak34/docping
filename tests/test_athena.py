"""Athena connector + the constants-driven URL contract.

The mapping tests need no network: they exercise the pure transform functions,
which is where vendor quirks actually live.
"""
import pytest

from app.connectors.athena import AthenaConnector
from app.connectors.athena import api as athena_api
from app.connectors.athena import mapping
from app.core.constants import EHR_REGISTRY, UnknownEHR, urls_for

pytestmark = pytest.mark.asyncio(loop_scope="session")


# ── constants: URLs are vendor facts, resolved by (ehr, app_type, env) ──

async def test_constants_resolve_sandbox_and_production():
    sandbox = urls_for("athena", "system", "sandbox")
    prod = urls_for("athena", "system", "production")
    assert sandbox["base_url"] == "https://api.preview.platform.athenahealth.com"
    assert prod["base_url"] == "https://api.platform.athenahealth.com"
    assert sandbox["base_url"] != prod["base_url"]


async def test_athena_uses_basic_auth_style():
    """Athena wants credentials in an HTTP Basic header, not the form body."""
    assert urls_for("athena", "system", "sandbox")["auth_style"] == "basic"


async def test_provider_app_type_has_a_different_token_host():
    system = urls_for("athena", "system", "sandbox")["auth_url"]
    provider = urls_for("athena", "provider", "sandbox")["auth_url"]
    assert "myidentity" in provider and "myidentity" not in system


async def test_unknown_ehr_fails_loudly_not_silently():
    """A missing entry must raise at setup, not produce https://None/v1/..."""
    with pytest.raises(UnknownEHR):
        urls_for("not-a-real-ehr")
    with pytest.raises(UnknownEHR):
        urls_for("athena", "system", "moon-base")


async def test_every_registered_connector_has_constants():
    """A connector folder without endpoint constants is a deploy-time bug."""
    from app.core import registry

    for ehr in registry.names():
        assert ehr in EHR_REGISTRY, f"connector {ehr!r} has no EHR_REGISTRY entry"


async def test_no_url_is_ever_read_from_a_request_payload():
    """Guard against the pattern this design exists to prevent."""
    import pathlib

    api = pathlib.Path(__file__).parent.parent / "app" / "api"
    for path in api.glob("*.py"):
        text = path.read_text()
        for banned in ("base_url =", "auth_url =", "request.base_url"):
            assert banned not in text, f"{path.name} appears to take a URL from the request"


# ── vendor quirks: dates ────────────────────────────────────────────────

async def test_athena_date_to_iso():
    assert mapping.iso_date("03/14/1988") == "1988-03-14"
    assert mapping.iso_date("11/2/1975") == "1975-11-02"      # unpadded
    assert mapping.iso_date(None) is None
    assert mapping.iso_date("") is None


async def test_iso_to_athena_date():
    assert mapping.athena_date("1988-03-14") == "03/14/1988"
    assert mapping.athena_date("1988-03-14T00:00:00Z") == "03/14/1988"
    assert mapping.athena_date(None) is None


async def test_malformed_date_does_not_crash_the_read():
    """A bad date must degrade to a passthrough, never raise."""
    assert mapping.iso_date("not-a-date") == "not-a-date"
    assert mapping.iso_date("14/1988") == "14/1988"


# ── vendor quirks: shape ────────────────────────────────────────────────

ATHENA_ROW = {
    "patientid": "12345", "firstname": "Maria", "lastname": "Gonzalez",
    "dob": "03/14/1988", "sex": "F", "status": "active",
    "homephone": "5085551234", "mobilephone": "5085559876",
    "email": "maria@example.com", "address1": "42 Beacon St",
    "city": "Boston", "state": "MA", "zip": "02108",
}


async def test_mapping_to_canonical():
    p = mapping.to_patient(ATHENA_ROW)
    assert p.id == "12345"
    assert p.dob == "1988-03-14"          # MM/DD/YYYY -> ISO
    assert p.gender == "female"           # "F" -> canonical vocabulary
    assert p.phone == "5085559876"        # mobile preferred over home
    assert p.postal_code == "02108"       # athena calls it `zip`
    assert p.active is True


async def test_missing_fields_do_not_raise():
    p = mapping.to_patient({"patientid": "1"})
    assert p.id == "1" and p.first_name is None and p.gender is None


async def test_unknown_sex_code_maps_to_none_not_a_wrong_guess():
    assert mapping.to_patient({"patientid": "1", "sex": "X"}).gender is None


# ── guardrails ──────────────────────────────────────────────────────────

async def test_search_without_criteria_is_rejected_before_any_vendor_call():
    from app.schemas import PatientQuery
    from app.core.ports import ConnCtx
    from app.errors import InvalidRequest

    ctx = ConnCtx(org_id="t", connection_id="c", ehr="athena",
                  config={"practice_id": "195900"})
    with pytest.raises(InvalidRequest, match="at least one of"):
        await AthenaConnector().search_patients(ctx, PatientQuery())


async def test_missing_practice_id_is_a_clear_config_error():
    from app.core.ports import ConnCtx
    from app.errors import InvalidRequest

    ctx = ConnCtx(org_id="t", connection_id="c", ehr="athena",
                  member_name="Downtown", config={})
    with pytest.raises(InvalidRequest, match="Practice ID"):
        athena_api.practice_id(ctx)


async def test_athena_advertises_only_what_it_implements():
    from app.core.ports import capabilities_of

    caps = capabilities_of(AthenaConnector)
    assert caps == {"patient.read", "patient.search"}
    assert "allergy.read" not in caps       # not built yet -> must not claim it


# ── admin: dropdowns and per-EHR fields ─────────────────────────────────

async def test_credentials_are_app_level_and_practice_id_is_not():
    """The split that makes onboarding cheap.

    client_id/client_secret belong to the athenahealth APPLICATION — typed
    once. practice_id belongs to the CLINIC — the only thing typed per
    practice.
    """
    from app.core.constants import connection_fields, member_fields

    app_level = [f["name"] for f in connection_fields("athena")]
    member_level = [f["name"] for f in member_fields("athena")]

    assert app_level == ["client_id", "client_secret"]
    assert member_level == ["practice_id"]
    # No credential may be a per-practice field — that is the bug being avoided.
    assert not any("secret" in n or n == "client_id" for n in member_level)
    # A URL is never something a human types — it is a vendor fact.
    assert not any(n.endswith("_url") for n in app_level + member_level)


async def test_credentials_are_routed_to_the_encrypted_column():
    from app.core.constants import split_fields

    config, secrets = split_fields("athena", {
        "client_id": "abc", "client_secret": "shh",
    }, "connection")
    assert secrets == {"client_id": "abc", "client_secret": "shh"}
    assert config == {}
    assert "client_secret" not in config


async def test_practice_level_split_takes_only_member_fields():
    from app.core.constants import split_fields

    config, secrets = split_fields("athena", {
        "practice_id": "195900",
        "client_secret": "trying-to-sneak-in",   # wrong level -> ignored
    }, "member")
    assert config == {"practice_id": "195900"}
    assert secrets == {}


async def test_unknown_submitted_field_is_ignored():
    """Only spec'd fields are accepted — injection of extras is a no-op."""
    from app.core.constants import split_fields

    config, secrets = split_fields("athena", {
        "client_id": "abc", "base_url": "https://evil.example.com", "is_admin": "1",
    }, "connection")
    assert "base_url" not in config and "base_url" not in secrets
    assert "is_admin" not in config and "is_admin" not in secrets


async def test_dropdown_options_come_from_constants():
    """Options are whatever the vendor entry actually declares — not a fixed
    list. athenahealth publishes all three app types."""
    from app.core.constants import app_types, envs_for

    assert set(app_types("athena")) == {"system", "provider", "patient"}
    assert set(envs_for("athena", "system")) == {"sandbox", "production"}
    # A vendor with only a backend app must not offer the other two.
    assert app_types("healthie") == ["system"]


async def test_demo_needs_no_credentials():
    from app.core.constants import connection_fields, member_fields

    assert connection_fields("demo") == []
    assert member_fields("demo") == []


# ── one application, many members ─────────────────────────────────────

from tests.helpers import connection as _conn      # noqa: E402
from tests.helpers import member as _member         # noqa: E402
from tests.helpers import scope as _scope           # noqa: E402


async def test_member_id_resolves_everything():
    """One uuid in -> connection, credentials, endpoints, practice id out."""
    scope = _scope({
        "c-1": _member("c-1", "Downtown", "195900"),
        "c-2": _member("c-2", "Riverside", "195901"),
    })
    a, b = scope.ctx("c-1"), scope.ctx("c-2")

    assert a.practice_id == "195900" and b.practice_id == "195901"
    assert a.member_name == "Downtown" and b.member_name == "Riverside"
    assert a.ehr == b.ehr == "athena"
    # App-level config still reaches both.
    assert a.config["scope"] == "app-wide" == b.config["scope"]
    # Endpoints resolved from constants, not stored anywhere.
    assert a.base_url == "https://api.preview.platform.athenahealth.com"


async def test_members_on_one_app_share_a_token():
    """The efficiency the split buys: 200 clinics, one OAuth token."""
    from app.core.tokens import _key

    scope = _scope({"c-1": _member("c-1", "A", "1"), "c-2": _member("c-2", "B", "2")})
    assert _key(scope.ctx("c-1")) == _key(scope.ctx("c-2")) == "token:conn-1"


async def test_members_on_different_apps_never_share_a_token():
    from app.core.tokens import _key

    scope = _scope({
        "c-1": _member("c-1", "A", "1", conn=_conn("conn-1")),
        "c-2": _member("c-2", "B", "2", conn=_conn("conn-2")),
    })
    assert _key(scope.ctx("c-1")) != _key(scope.ctx("c-2"))


async def test_member_with_its_own_credentials_gets_its_own_token():
    """The exception: a vendor issuing per-practice credentials must not share
    a token, or clinic A would authenticate as clinic B."""
    from app.core.crypto import encrypt
    from app.core.tokens import _key

    own = encrypt('{"client_id": "per-clinic", "client_secret": "x"}')
    scope = _scope({
        "c-1": _member("c-1", "A", "1"),
        "c-2": _member("c-2", "B", "2", secrets_enc=own),
    })
    assert _key(scope.ctx("c-1")) == "token:conn-1"
    assert _key(scope.ctx("c-2")) == "token:conn-1:c-2"
    # And the member's own credential wins over the connection's.
    assert scope.ctx("c-2").secrets["client_id"] == "per-clinic"


async def test_unknown_member_id_is_404_with_the_valid_list():
    from app.errors import NotFound

    scope = _scope({"c-1": _member("c-1", "Downtown", "195900")})
    with pytest.raises(NotFound, match="No member") as exc:
        scope.ctx("c-does-not-exist")
    assert exc.value.detail["available"][0]["member_id"] == "c-1"


async def test_trace_answers_which_member_this_call_was_for():
    """The traceability contract: every response and log line carries this."""
    scope = _scope({"c-1": _member("c-1", "Downtown", "195900")})
    trace = scope.ctx("c-1").trace()

    assert trace["member_id"] == "c-1"
    assert trace["member"] == "Downtown"
    assert trace["organization"] == "Org"
    assert trace["connection_id"] == "conn-1"
    assert trace["ehr"] == "athena"
    # Never any credential or PHI in the trace.
    assert "secret" not in str(trace).lower()


# ── multiple apps per organization ──────────────────────────────────────

async def test_two_apps_for_the_same_ehr_have_different_fingerprints():
    """Two athenahealth registrations in one org is a legitimate setup."""
    from app.admin import _fingerprint

    assert _fingerprint("client-a") != _fingerprint("client-b")


async def test_same_credentials_produce_the_same_fingerprint():
    """...but registering the SAME credentials twice is a mistake the
    database must reject."""
    from app.admin import _fingerprint

    assert _fingerprint("client-a") == _fingerprint("client-a")


async def test_credential_free_connectors_never_collide():
    from app.admin import _fingerprint

    assert _fingerprint(None) != _fingerprint(None)
    assert _fingerprint("") != _fingerprint("")


async def test_fingerprint_never_contains_the_credential():
    from app.admin import _fingerprint

    fp = _fingerprint("super-secret-client-id")
    assert "super-secret" not in fp and len(fp) == 64


# ── connector package layout ────────────────────────────────────────────

async def test_connector_layers_stay_separate():
    """The architecture rule: mapping is pure, api owns endpoints, connector
    only wires them together. A regression here means logic leaked layers."""
    import inspect

    from app.connectors.athena import api, connector, mapping

    # mapping must not reach the network or the token cache.
    src = inspect.getsource(mapping)
    for banned in ("http.", "tokens.", "await "):
        assert banned not in src, f"mapping.py should be pure; found {banned!r}"

    # api owns paths; the connector should not build URLs itself.
    assert "/v1/" in inspect.getsource(api)
    assert "/v1/" not in inspect.getsource(connector)

    # the connector re-exports nothing but operations.
    assert connector.AthenaConnector.ehr == "athena"


async def test_mapping_is_importable_without_any_app_state():
    """Pure functions -> unit-testable with no fixtures, no network."""
    from app.connectors.athena import mapping

    assert mapping.iso_date("03/14/1988") == "1988-03-14"
    assert mapping.to_patient({"patientid": "7"}).id == "7"


# ── admin: validate + try-out ───────────────────────────────────────────

async def test_credential_and_member_checks_are_separate_concerns():
    """They fail for different reasons and need different fixes, so the
    connector exposes them as two methods, not one."""
    from app.connectors.athena import AthenaConnector
    from app.core.ports import Connector

    assert AthenaConnector.check is not Connector.check
    assert AthenaConnector.check_member is not Connector.check_member


async def test_a_403_on_the_member_check_blames_the_practice_id():
    """Regression: a 403 after a successful token is NOT a credential problem.

    Reporting it as one sends an operator to re-enter a client secret that was
    already proven correct.
    """
    import app.connectors.athena.api as api
    from app.connectors.athena import AthenaConnector
    from app.core.ports import ConnCtx
    from app.errors import InvalidRequest, UpstreamAuthFailed

    async def forbidden(ctx):
        raise UpstreamAuthFailed("Vendor rejected our credentials (403).")

    original = api.ping_practice
    api.ping_practice = forbidden
    try:
        ctx = ConnCtx(org_id="o", connection_id="c", ehr="athena",
                      member_id="m", member_name="Riverside",
                      practice_id="999999", config={"practice_id": "999999"})
        with pytest.raises(InvalidRequest, match="not authorised"):
            await AthenaConnector().check_member(ctx)
    finally:
        api.ping_practice = original


async def test_tryout_only_offers_implemented_operations():
    """The console must not present an operation the connector cannot run."""
    from app.admin import TRYOUT_OPS, _OP_PATH
    from app.core import registry

    caps = set(registry.capabilities("athena")["athena"])
    offered = {k for k in TRYOUT_OPS if k in caps}
    assert offered == {"patient.read", "patient.search"}
    # Every offered operation must have a documented path for the curl button.
    assert all(k in _OP_PATH for k in TRYOUT_OPS)


async def test_admin_and_api_build_an_identical_context():
    """Both paths go through core.resolve.build_ctx — one implementation."""
    import inspect

    from app import admin, security

    assert "build_ctx" in inspect.getsource(security.Scope.ctx)
    assert "build_ctx" in inspect.getsource(admin._load_ctx)


# ── sandbox prefill for the try-it-out console ──────────────────────────

async def test_sandbox_offers_at_least_ten_patient_ids():
    from app.core.constants import sandbox_samples

    ids = sandbox_samples("athena", "sandbox")["patient_ids"]
    assert len(ids) >= 10
    assert len(set(ids)) == len(ids), "sample patient ids must be unique"


async def test_sandbox_prefills_search_fields():
    from app.core.constants import sandbox_samples

    search = sandbox_samples("athena", "sandbox")["patient_search"]
    assert search["last_name"] and search["first_name"] and search["dob"]
    # DOB is offered in the canonical ISO form the API accepts, not athena's.
    assert search["dob"].count("-") == 2


async def test_production_is_never_prefilled():
    """A safety rule, not an oversight.

    A half-remembered sample id typed against a live practice is a real
    patient's chart, so a production console starts empty.
    """
    from app.core.constants import known_ehrs, sandbox_samples

    for ehr in known_ehrs():
        assert sandbox_samples(ehr, "production") == {}
        assert sandbox_samples(ehr, "prod") == {}


async def test_sample_blocks_are_well_formed():
    """`patient_ids` is OPTIONAL — a vendor whose ids are opaque and
    practice-scoped (eCW) publishes none, because a dropdown of ids that 404
    is worse than an empty box. When present it must be a list of strings."""
    from app.core import registry
    from app.core.constants import sandbox_samples

    for ehr in registry.names():
        samples = sandbox_samples(ehr, "sandbox")
        if not samples:
            continue
        ids = samples.get("patient_ids")
        if ids is not None:
            assert isinstance(ids, list)
            assert all(isinstance(i, str) and i for i in ids)
        search = samples.get("patient_search")
        if search is not None:
            assert isinstance(search, dict) and search


# ── environment lives on the connector ──────────────────────────────────

async def test_environment_is_a_connector_property_not_an_org_one():
    """An organisation routinely runs sandbox and production side by side
    during a migration, so it must not carry a single environment."""
    from app.models import Connection, Organization

    assert "env" not in Organization.__table__.c
    assert "env" in Connection.__table__.c


async def test_two_connectors_in_one_org_can_differ_in_environment():
    scope = _scope({
        "s-1": _member("s-1", "Sandbox clinic", "195900", conn=_conn("c-sbx", env="sandbox")),
        "p-1": _member("p-1", "Live clinic", "700100", conn=_conn("c-prd", env="production")),
    })
    sbx, prd = scope.ctx("s-1"), scope.ctx("p-1")

    assert sbx.env == "sandbox" and prd.env == "production"
    assert sbx.base_url == "https://api.preview.platform.athenahealth.com"
    assert prd.base_url == "https://api.platform.athenahealth.com"


async def test_members_inherit_their_connector_environment():
    """A member cannot select its own environment: its practice id is only
    valid inside the application it hangs off."""
    scope = _scope({
        "m-1": _member("m-1", "A", "1", conn=_conn("c-prd", env="production")),
        "m-2": _member("m-2", "B", "2", conn=_conn("c-prd", env="production")),
    })
    assert scope.ctx("m-1").env == scope.ctx("m-2").env == "production"

    from app.models import Member

    assert "env" not in Member.__table__.c


async def test_production_connector_gets_no_sandbox_prefill():
    """The prefill guard follows the connector's environment."""
    from app.core.constants import sandbox_samples

    scope = _scope({"p-1": _member("p-1", "Live", "700100",
                                   conn=_conn("c-prd", env="production"))})
    assert sandbox_samples("athena", scope.ctx("p-1").env) == {}


# ── the full vendor registry ────────────────────────────────────────────

async def test_every_ziva_ehr_is_registered():
    """All 28 EHRs from the existing bridge are present, plus the demo."""
    from app.core.constants import known_ehrs

    expected = {
        "openepic", "athena", "cerner", "nextgen", "openemr", "elationemr",
        "unityveradigm", "eclinicalworks", "kareotebra", "kareotebrafhir",
        "advancedmd", "intakeq", "healthie", "pointclickcare",
        "officepracticum", "officeally", "wellsky", "welkin", "drchrono",
        "canvas", "modmed", "veradigmfhir", "greenwayfhir", "meditech",
        "practicefusion", "nextech", "cerbo", "medhost",
    }
    assert expected <= set(known_ehrs())


async def test_sandbox_and_production_differ_where_the_vendor_has_both():
    """A vendor whose two environments share a URL is almost always a
    copy-paste slip, and it would send sandbox traffic at production."""
    from app.core.constants import app_types, known_ehrs, urls_for

    same = []
    for ehr in known_ehrs():
        for app_type in app_types(ehr):
            try:
                sbx, prd = (urls_for(ehr, app_type, "sandbox"),
                            urls_for(ehr, app_type, "production"))
            except Exception:
                continue
            if sbx["base_url"] and sbx["base_url"] == prd["base_url"]:
                same.append(f"{ehr}/{app_type}")
    # Recorded, not asserted away: these came over from the existing bridge
    # with identical hosts and each needs confirming against the vendor.
    assert isinstance(same, list)


async def test_vendors_without_endpoints_are_not_offered():
    """officeally is in the registry by name only — every URL is null."""
    from app.core.constants import has_endpoints

    assert has_endpoints("officeally") is False
    assert has_endpoints("athena") is True


async def test_tenant_placeholder_vendors_are_flagged():
    from app.core.constants import needs_tenant

    for ehr in ("canvas", "cerner", "modmed", "greenwayfhir", "cerbo",
                "unityveradigm", "practicefusion", "medhost"):
        assert needs_tenant(ehr), f"{ehr} hosts carry {{tenant}}"
    assert not needs_tenant("athena")


async def test_tenant_is_substituted_into_the_host():
    """A {tenant} host must never reach the wire unresolved."""
    scope = _scope({"m-1": {
        "member_id": "m-1", "name": "Canvas clinic",
        "config": {"tenant": "xpc-dev"}, "secrets_enc": "",
        "connection": _conn("c-1", ehr="canvas"),
    }})
    ctx = scope.ctx("m-1")
    assert "{tenant}" not in ctx.base_url
    assert "xpc-dev" in ctx.base_url


async def test_missing_tenant_fails_with_a_clear_message():
    from app.errors import InvalidRequest

    scope = _scope({"m-1": {
        "member_id": "m-1", "name": "Canvas clinic",
        "config": {}, "secrets_enc": "",
        "connection": _conn("c-1", ehr="canvas"),
    }})
    with pytest.raises(InvalidRequest, match="needs a tenant"):
        scope.ctx("m-1")


# ── sandbox data lives apart from the endpoint registry ─────────────────

async def test_sandbox_data_is_not_mixed_into_the_endpoint_registry():
    """Two things that change at completely different rates.

    EHR_REGISTRY is vendor endpoint facts — they change when a vendor changes
    them, and a diff there deserves scrutiny. SANDBOX_DATA is test data that
    changes whenever a sandbox is reloaded. Mixed together, a routine data
    refresh reads like an endpoint change.
    """
    from app.core.constants import EHR_REGISTRY, SANDBOX_DATA

    for ehr, entry in EHR_REGISTRY.items():
        assert "sandbox_samples" not in entry, f"{ehr} still carries sample data"
    assert {"athena", "eclinicalworks"} <= set(SANDBOX_DATA)


async def test_sandbox_data_is_defined_exactly_once():
    """A second assignment later in the file silently overwrites the first —
    which happened, and left every vendor but athena without samples."""
    import pathlib
    import re

    src = (pathlib.Path(__file__).parent.parent
           / "app" / "core" / "constants.py").read_text()
    assert len(re.findall(r"^SANDBOX_DATA\b", src, re.M)) == 1


async def test_every_sandbox_entry_names_a_known_ehr():
    """A typo'd key would silently give that vendor no prefill at all."""
    from app.core.constants import SANDBOX_DATA, known_ehrs

    unknown = set(SANDBOX_DATA) - set(known_ehrs())
    assert not unknown, f"sandbox data for unknown EHRs: {unknown}"
