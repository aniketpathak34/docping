"""eClinicalWorks connector + the shared FHIR R4 base.

The mapping tests need no network: they exercise pure functions, which is where
FHIR's ambiguities actually bite.
"""
import pytest

from app.connectors import fhir
from app.connectors.eclinicalworks import ECWConnector
from app.connectors.eclinicalworks import api as ecw_api
from app.connectors.eclinicalworks import mapping
from app.schemas import PatientQuery
from tests.helpers import connection as _conn
from tests.helpers import member as _member
from tests.helpers import scope as _scope

pytestmark = pytest.mark.asyncio(loop_scope="session")


# A resource shaped the way eCW actually returns one.
PATIENT = {
    "resourceType": "Patient",
    "id": "ecw-pat-003",
    "active": True,
    "identifier": [
        {"system": "urn:oid:2.16.840.1.113883.3.7204.1.4.1.1.mrn", "value": "MRN00003"},
        {"system": "urn:ietf:rfc:3986", "value": "ecw-pat-003"},
    ],
    "name": [
        {"use": "nickname", "family": "Sørensen", "given": ["Ani"]},
        {"use": "official", "family": "Sørensen", "given": ["Anika"]},
    ],
    "telecom": [
        {"system": "phone", "value": "5085550003", "use": "home"},
        {"system": "phone", "value": "6175550003", "use": "mobile"},
        {"system": "email", "value": "anika@example.com"},
    ],
    "gender": "female",
    "birthDate": "1988-02-09",
    "address": [
        {"use": "work", "line": ["1 Office Park"], "city": "Boston"},
        {"use": "home", "line": ["21 Commonwealth Ave"], "city": "Westborough",
         "state": "MA", "postalCode": "01503"},
    ],
}


# ── shared FHIR base ────────────────────────────────────────────────────

async def test_official_name_beats_a_nickname():
    """name[] is a list and order means nothing — `use` ranks it. Taking
    name[0] files a patient under whatever the server happened to list first."""
    p = fhir.to_patient(PATIENT)
    assert p.first_name == "Anika"          # official, not the "Ani" nickname


async def test_mobile_number_is_preferred():
    assert fhir.to_patient(PATIENT).phone == "6175550003"


async def test_home_address_beats_a_work_address():
    p = fhir.to_patient(PATIENT)
    assert p.city == "Westborough" and p.postal_code == "01503"


async def test_mrn_is_never_guessed_from_identifier_zero():
    """identifier[] routinely holds an SSN or an internal key. Without the
    'MR' marker the shared mapper returns None rather than leaking one."""
    assert fhir.mrn({"identifier": [{"system": "ssn", "value": "999-99-9999"}]}) is None
    assert fhir.mrn({"identifier": [
        {"type": {"coding": [{"code": "MR"}]}, "value": "A1"}]}) == "A1"


async def test_unknown_gender_maps_to_none():
    assert fhir.to_patient({"id": "1", "gender": "Male "}).gender is None
    assert fhir.to_patient({"id": "1", "gender": "male"}).gender == "male"


async def test_operation_outcome_entries_are_dropped_from_bundles():
    """Servers mix warnings into the results Bundle; mapping one yields a
    ghost patient with no data."""
    bundle = {"resourceType": "Bundle", "entry": [
        {"resource": {"resourceType": "OperationOutcome", "issue": [{"code": "warning"}]}},
        {"resource": {"resourceType": "Patient", "id": "p1"}},
    ]}
    resources = fhir.entries(bundle, "Patient")
    assert [r["id"] for r in resources] == ["p1"]


async def test_a_bare_resource_is_accepted_like_a_bundle():
    assert fhir.entries(PATIENT, "Patient")[0]["id"] == "ecw-pat-003"


# ── eCW's own deviations ────────────────────────────────────────────────

async def test_ecw_mrn_falls_back_to_the_identifier_system():
    """eCW often omits the 'MR' type marker and names the system instead."""
    assert fhir.mrn(PATIENT) is None            # strict lookup finds nothing
    assert mapping.to_patient(PATIENT).mrn == "MRN00003"   # eCW rule recovers it


async def test_ecw_fallback_still_refuses_an_unlabelled_identifier():
    resource = {"id": "1", "identifier": [{"system": "urn:ssn", "value": "999"}]}
    assert mapping.to_patient(resource).mrn is None


async def test_search_sends_only_what_ecw_accepts():
    """Verified against the live staging sandbox. Anything outside
    {name, birthdate} comes back as an OperationOutcome 400, so sending a
    parameter optimistically turns a good query into a failure.

        _count      "Unsupported query parameter(s): _count"
        family      "Does not know how to handle ... parameter [family]"
        identifier  "Exception while invoking Patient Data Access Layer"
    """
    params = mapping.search_params(PatientQuery(
        first_name="Marcus", last_name="Delgado", dob="1979-11-30",
        mrn="MRN1", email="x@y.z", phone="555", limit=10))

    assert set(params) == {"name", "birthdate"}
    assert params["name"] == "Marcus Delgado"
    # The ones that would 400 the whole request:
    for banned in ("_count", "family", "given", "identifier", "email", "phone"):
        assert banned not in params


async def test_paging_is_applied_locally_because_count_is_rejected():
    """eCW forbids `_count`, so a broad name returns every match. The page
    size has to be enforced on our side or a caller asking for 3 gets 50."""
    import inspect

    from app.connectors.eclinicalworks import connector

    src = inspect.getsource(connector.ECWConnector.search_patients)
    assert "[:query.limit]" in src


async def test_dob_needs_no_conversion_unlike_athena():
    params = mapping.search_params(PatientQuery(dob="1988-02-09T00:00:00Z"))
    assert params["birthdate"] == "1988-02-09"


async def test_a_search_without_a_name_is_refused_before_any_vendor_call():
    """eCW rejects both an unfiltered search and a birthdate-only one. Fail
    with the usable message rather than relaying an opaque vendor 400."""
    from app.core.ports import ConnCtx
    from app.errors import InvalidRequest

    ctx = ConnCtx(org_id="o", connection_id="c", ehr="eclinicalworks",
                  config={"practice_id": "P1"})
    for query in (PatientQuery(), PatientQuery(dob="1970-01-01")):
        with pytest.raises(InvalidRequest, match="needs a name"):
            await ECWConnector().search_patients(ctx, query)


async def test_ecw_declares_the_scope_its_token_endpoint_requires():
    """A scope-less assertion is answered with `invalid_client`, which reads
    as a credential fault and sends you hunting the wrong thing. Note
    `system/*.read` is rejected as invalid_scope — scopes are per resource."""
    from app.core.constants import urls_for

    for env in ("sandbox", "production"):
        scope = urls_for("eclinicalworks", "system", env).get("scope")
        assert scope, f"eCW/{env} has no scope; the token call will 401"
        assert "*" not in scope


async def test_scope_is_overridable_per_connector():
    """What a vendor grants differs per registration, so the default must not
    be the only option."""
    from app.core.constants import connection_fields

    names = [f["name"] for f in connection_fields("eclinicalworks")]
    assert "scope" in names
    scope_field = next(f for f in connection_fields("eclinicalworks")
                       if f["name"] == "scope")
    assert scope_field["required"] is False       # the default usually works


async def test_the_health_ping_uses_a_query_ecw_accepts():
    """An unfiltered or `_count` ping 400s, which would make every healthy
    connector report itself broken."""
    import inspect

    from app.connectors.eclinicalworks import api

    # Read the params the function actually sends, not its prose — a docstring
    # that explains why `_count` is avoided would otherwise fail this.
    src = inspect.getsource(api.ping_practice)
    body = src[src.index("return await"):]
    assert '"name"' in body and "_count" not in body


async def test_missing_practice_id_is_a_clear_config_error():
    from app.core.ports import ConnCtx
    from app.errors import InvalidRequest

    ctx = ConnCtx(org_id="o", connection_id="c", ehr="eclinicalworks",
                  member_name="Westborough", config={})
    with pytest.raises(InvalidRequest, match="Practice ID"):
        ecw_api.practice_id(ctx)


# ── SMART Backend Services auth ─────────────────────────────────────────

async def test_ecw_uses_jwt_assertion_not_a_shared_secret():
    from app.core.constants import connection_fields, urls_for

    assert urls_for("eclinicalworks", "system", "sandbox")["auth_style"] == "jwt_assertion"
    names = [f["name"] for f in connection_fields("eclinicalworks")]
    # Neither a shared secret NOR a pasted key. `scope` is optional config,
    # not a credential.
    assert names == ["client_id", "scope"]
    assert "client_secret" not in names and "private_key" not in names


async def test_assertion_is_signed_and_scoped_to_the_token_endpoint():
    """A captured assertion must not be replayable elsewhere, so `aud` is the
    token endpoint and the lifetime is short."""
    import jwt as pyjwt

    from app.core.ports import ConnCtx
    from app.core.tokens import _client_assertion

    private = open("/srv/stub/keys/ecw_private.pem").read()
    public = open("/srv/stub/keys/ecw_public.pem").read()

    ctx = ConnCtx(org_id="o", connection_id="c", ehr="eclinicalworks",
                  auth_url="https://token.example/oauth2/token",
                  secrets={"client_id": "cid", "private_key": private})
    token = _client_assertion(ctx, "cid", ctx.auth_url)

    claims = pyjwt.decode(token, public, algorithms=["RS384"],
                          audience="https://token.example/oauth2/token")
    assert claims["iss"] == claims["sub"] == "cid"
    assert claims["jti"]                      # replay guard
    assert claims["exp"]                      # short-lived


async def test_a_missing_private_key_fails_before_any_network_call():
    from app.core.ports import ConnCtx
    from app.core.tokens import _client_assertion
    from app.errors import UpstreamAuthFailed

    ctx = ConnCtx(org_id="o", connection_id="c", ehr="eclinicalworks", secrets={})
    with pytest.raises(UpstreamAuthFailed, match="private key"):
        _client_assertion(ctx, "cid", "https://token.example")


async def test_ecw_advertises_only_what_it_implements():
    from app.core.ports import capabilities_of

    assert capabilities_of(ECWConnector) == {"patient.read", "patient.search"}


async def test_connector_layers_stay_separate():
    """Same architecture rule as athena: mapping pure, api owns paths."""
    import inspect

    from app.connectors.eclinicalworks import api, connector, mapping as m

    src = inspect.getsource(m)
    for banned in ("http.", "tokens.", "await "):
        assert banned not in src, f"mapping.py should be pure; found {banned!r}"
    assert "/Patient" in inspect.getsource(api)
    assert "/Patient" not in inspect.getsource(connector)


# ── keypair generation and the published JWKS ───────────────────────────

async def test_no_one_is_asked_to_paste_a_private_key():
    """The whole point of the JWKS flow. A PEM in a form field ends up in a
    clipboard, a browser history and a support ticket."""
    from app.core.constants import connection_fields, needs_keypair

    names = [f["name"] for f in connection_fields("eclinicalworks")]
    # Neither a shared secret NOR a pasted key. `scope` is optional config,
    # not a credential.
    assert names == ["client_id", "scope"]
    assert "private_key" not in names and "client_secret" not in names
    assert needs_keypair("eclinicalworks") is True
    assert needs_keypair("athena") is False


async def test_a_keypair_is_generated_when_the_connector_is_created():
    import inspect

    from app import admin

    src = inspect.getsource(admin.Connectors.create)
    assert "needs_keypair(ehr)" in src
    assert "keys.generate_private_pem()" in src


async def test_the_published_jwks_never_contains_private_material():
    from app.core import keys

    pem = keys.generate_private_pem()
    document = keys.jwks(pem)
    key = document["keys"][0]

    # RSA private components: d, p, q, dp, dq, qi. None may appear.
    assert not ({"d", "p", "q", "dp", "dq", "qi"} & set(key))
    assert set(key) == {"kty", "use", "alg", "kid", "n", "e"}
    assert "PRIVATE" not in str(document)


async def test_kid_is_derived_from_the_key_not_random():
    """A stored random id can drift from the key it names. RFC 7638 makes the
    thumbprint a function of the key, so JWKS and assertion always agree."""
    from app.core import keys

    pem = keys.generate_private_pem()
    assert keys.thumbprint(pem) == keys.thumbprint(pem)
    assert keys.thumbprint(pem) != keys.thumbprint(keys.generate_private_pem())
    assert keys.public_jwk(pem)["kid"] == keys.thumbprint(pem)


async def test_the_assertion_names_its_key_in_the_header():
    """Without `kid`, a vendor holding two keys during a rotation has to try
    both — and some reject the assertion instead."""
    import jwt as pyjwt

    from app.core import keys
    from app.core.ports import ConnCtx
    from app.core.tokens import _client_assertion

    pem = keys.generate_private_pem()
    ctx = ConnCtx(org_id="o", connection_id="c", ehr="eclinicalworks",
                  auth_url="https://token.example/t",
                  secrets={"client_id": "cid", "private_key": pem})
    token = _client_assertion(ctx, "cid", ctx.auth_url)

    assert pyjwt.get_unverified_header(token)["kid"] == keys.thumbprint(pem)


async def test_rotation_publishes_both_keys_then_drops_the_old_one():
    """A hard cutover 401s every call until the vendor re-fetches, so the old
    key stays published during the overlap."""
    from app.core import keys

    old, new = keys.generate_private_pem(), keys.generate_private_pem()

    overlap = keys.jwks(new, old)
    assert len(overlap["keys"]) == 2
    assert {k["kid"] for k in overlap["keys"]} == {keys.thumbprint(new),
                                                   keys.thumbprint(old)}

    after = keys.jwks(new)
    assert [k["kid"] for k in after["keys"]] == [keys.thumbprint(new)]


async def test_jwks_endpoint_is_public_and_unenumerable(client):
    """Vendors fetch it with no credentials of ours. An unknown id must not
    confirm whether a connector exists."""
    import uuid as _uuid

    r = await client.get(f"/.well-known/jwks/{_uuid.uuid4()}.json")
    assert r.status_code == 200
    assert r.json() == {"keys": []}

    # A malformed id must not 500 a public endpoint either.
    bad = await client.get("/.well-known/jwks/not-a-uuid.json")
    assert bad.status_code == 200 and bad.json() == {"keys": []}


# ── one JWKS URL for every connector ────────────────────────────────────

async def test_all_known_jwks_is_public(client):
    r = await client.get("/all-known-jwks")
    assert r.status_code == 200
    assert "keys" in r.json()
    assert "max-age" in r.headers.get("cache-control", "")


async def test_all_known_jwks_carries_no_private_material(client):
    r = await client.get("/all-known-jwks")
    text = r.text
    assert "PRIVATE" not in text and "BEGIN" not in text
    for key in r.json()["keys"]:
        assert set(key) == {"kty", "use", "alg", "kid", "n", "e"}


async def test_the_shared_document_is_deduped_and_stably_ordered():
    """A document that reshuffles per request defeats vendor-side HTTP caching
    and makes a diff impossible to read."""
    from app.api.wellknown import _document
    from app.core import keys

    a, b = keys.generate_private_pem(), keys.generate_private_pem()

    once = _document([a, b, a])          # `a` listed twice
    assert len(once["keys"]) == 2

    twice = _document([b, a])            # different input order
    assert [k["kid"] for k in once["keys"]] == [k["kid"] for k in twice["keys"]]


async def test_an_unreadable_key_does_not_break_the_whole_document():
    """One corrupt row must not stop every other connector's key being served."""
    from app.api.wellknown import _document
    from app.core import keys

    good = keys.generate_private_pem()
    document = _document([good, "-----BEGIN PRIVATE KEY-----\nnonsense\n-----END PRIVATE KEY-----"])
    assert [k["kid"] for k in document["keys"]] == [keys.thumbprint(good)]


async def test_a_vendor_can_select_our_key_out_of_a_shared_document():
    """The property the shared URL depends on: many keys published, and the
    assertion's `kid` still resolves exactly one."""
    import jwt as pyjwt

    from app.api.wellknown import _document
    from app.core import keys
    from app.core.ports import ConnCtx
    from app.core.tokens import _client_assertion

    ours = keys.generate_private_pem()
    others = [keys.generate_private_pem() for _ in range(4)]
    document = _document([*others, ours])

    ctx = ConnCtx(org_id="o", connection_id="c", ehr="eclinicalworks",
                  auth_url="https://token.example/t",
                  secrets={"client_id": "cid", "private_key": ours})
    assertion = _client_assertion(ctx, "cid", ctx.auth_url)

    key_set = pyjwt.PyJWKSet.from_dict(document)
    kid = pyjwt.get_unverified_header(assertion)["kid"]
    signing_key = next(k for k in key_set.keys if k.key_id == kid)

    claims = pyjwt.decode(assertion, signing_key.key, algorithms=["RS384"],
                          audience="https://token.example/t")
    assert claims["iss"] == "cid"


async def test_key_changes_invalidate_the_cached_document():
    """The document is cached for vendors that poll it, so every path that
    creates, replaces or deletes a key must bust it — otherwise a new key
    stays unpublished until the TTL expires.

    Key changes moved to the Signing Keys screen, so its handlers are on this
    list too."""
    import inspect

    from app import admin

    for handler in (admin.Connectors.create, admin.Connectors.delete,
                    admin.Connectors.bulk_delete, admin.SigningKeys.generate,
                    admin.SigningKeys.import_key, admin.SigningKeys.remove):
        src = inspect.getsource(handler)
        assert "invalidate_jwks" in src, f"{handler.__name__} does not bust the JWKS cache"


# ── importing an existing key ───────────────────────────────────────────

async def test_a_valid_key_is_normalised_to_pkcs8():
    """Keys arrive as PKCS#1 or PKCS#8; store one shape so later reads never
    have to branch."""
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import rsa

    from app.core import keys

    pkcs1 = rsa.generate_private_key(public_exponent=65537, key_size=2048
        ).private_bytes(ser.Encoding.PEM, ser.PrivateFormat.TraditionalOpenSSL,
                        ser.NoEncryption()).decode()
    assert "RSA PRIVATE KEY" in pkcs1

    stored = keys.validate_private_pem(pkcs1)
    assert stored.startswith("-----BEGIN PRIVATE KEY-----")
    assert keys.thumbprint(stored) == keys.thumbprint(pkcs1)   # same key


async def test_import_rejects_what_a_vendor_would_reject_later():
    """Each of these would otherwise surface as an opaque 401 days later."""
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec, rsa

    from app.core import keys

    def pem(key):
        return key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                                 ser.NoEncryption()).decode()

    cases = [
        ("", "No key content"),
        ("hello world", "does not look like a PEM"),
        ("-----BEGIN PUBLIC KEY-----\nx\n-----END PUBLIC KEY-----", "PUBLIC key"),
        (pem(ec.generate_private_key(ec.SECP256R1())), "requires an RSA key"),
        (pem(rsa.generate_private_key(public_exponent=65537, key_size=1024)),
         "at least 2048"),
    ]
    for content, expected in cases:
        with pytest.raises(keys.InvalidKey, match=expected):
            keys.validate_private_pem(content)


async def test_a_passphrase_protected_key_is_refused_clearly():
    """The bridge signs unattended — there is nobody to prompt."""
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import rsa

    from app.core import keys

    protected = rsa.generate_private_key(public_exponent=65537, key_size=2048
        ).private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                        ser.BestAvailableEncryption(b"secret")).decode()
    with pytest.raises(keys.InvalidKey, match="passphrase"):
        keys.validate_private_pem(protected)


async def test_an_uploaded_file_wins_over_a_leftover_textarea():
    """Both fields can be filled; the file must win, or a stale paste silently
    overrides the file just chosen."""
    import inspect

    from app import admin

    src = inspect.getsource(admin.SigningKeys.import_key)
    file_at = src.index('form.get("key_file")')
    text_at = src.index('form.get("key_text")')
    assert file_at < text_at, "the textarea is read before the file"
    assert "if not pem.strip():" in src


async def test_member_keys_are_published_too():
    """A per-practice key signs real assertions, so it must appear in the
    JWKS — otherwise the vendor could never verify it."""
    import inspect

    from app.api import wellknown

    src = inspect.getsource(wellknown._all_pems)
    assert "Member" in src and "members" in src


async def test_a_member_key_gets_its_own_token_cache_entry():
    from app.core.tokens import _key

    shared = _scope({"m-1": _member("m-1", "A", "1")}).ctx("m-1")
    assert _key(shared) == "token:conn-1"

    from app.core.crypto import encrypt

    own = _scope({"m-2": {
        "member_id": "m-2", "name": "B", "config": {"practice_id": "2"},
        "secrets_enc": encrypt('{"private_key": "x"}'),
        "connection": _conn("conn-1"),
    }}).ctx("m-2")
    assert _key(own) == "token:conn-1:m-2"


async def test_only_a_member_key_can_be_removed():
    """A connector with no key cannot sign at all, so removal is member-only."""
    import inspect

    from app import admin

    src = inspect.getsource(admin.SigningKeys.remove)
    assert 'target.startswith("member:")' in src
