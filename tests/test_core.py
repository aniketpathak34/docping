"""The behaviours that must never regress.

Each test locks in a property the design depends on. If one of these fails,
something structural broke — not a detail.
"""
import pytest

pytestmark = pytest.mark.asyncio(loop_scope="session")


# ── health ──────────────────────────────────────────────────────────────

async def test_healthz(client):
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_readyz_checks_dependencies(client):
    r = await client.get("/readyz")
    assert r.json()["checks"] == {"postgres": True, "redis": True}


async def test_every_response_carries_a_request_id(client):
    r = await client.get("/healthz")
    assert r.headers["x-request-id"]


# ── auth: the property that matters most ────────────────────────────────

async def test_no_key_is_rejected(client, member_id):
    r = await client.get(f"/v1/members/{member_id}/patients/p-1")
    assert r.status_code == 401
    assert r.json()["error"]["type"] == "unauthorized"


async def test_bad_key_is_rejected(client, member_id):
    r = await client.get(f"/v1/members/{member_id}/patients/p-1", headers={"X-API-Key": "zbk_nope"})
    assert r.status_code == 401


async def test_bad_key_message_does_not_leak_whether_an_org_exists(client, member_id):
    """Unknown, inactive, and wrong keys must be indistinguishable."""
    path = f"/v1/members/{member_id}/patients/p-1"
    a = await client.get(path, headers={"X-API-Key": "zbk_aaa"})
    b = await client.get(path, headers={"X-API-Key": "zbk_bbb"})
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


async def test_valid_key_works(client, auth, member_id):
    r = await client.get(f"/v1/members/{member_id}/patients/p-1", headers=auth)
    assert r.status_code == 200
    assert r.json()["data"]["id"] == "p-1"


async def test_a_member_id_from_another_org_is_not_reachable(client, tenant, other_key):
    """The isolation guarantee, stated as an attack.

    Org A's key + Org B's member uuid must fail. The bundle behind a key only
    ever contains that org's own members, so B's id is simply not there.
    """
    key_a, members_a = tenant
    key_b, members_b = other_key
    mine, theirs = members_a["demo"], members_b["demo"]
    assert mine != theirs

    ok = await client.get(f"/v1/members/{mine}/patients/p-1", headers={"X-API-Key": key_a})
    assert ok.status_code == 200

    cross = await client.get(f"/v1/members/{theirs}/patients/p-1",
                             headers={"X-API-Key": key_a})
    assert cross.status_code == 404
    assert cross.json()["error"]["type"] == "not_found"


async def test_every_response_names_the_member_it_ran_for(client, auth, member_id):
    """Traceability: who was this call for? Answered in meta and in a header."""
    r = await client.get(f"/v1/members/{member_id}/patients/p-1", headers=auth)
    meta = r.json()["meta"]
    assert meta["member_id"] == member_id
    assert meta["member"] and meta["organization"] and meta["connection_id"]
    assert meta["ehr"] == "demo"
    assert r.headers["x-member-id"] == member_id


# ── capabilities are derived, never declared ────────────────────────────

async def test_capabilities_match_implemented_methods(client):
    from app.connectors.demo import DemoConnector
    from app.core.ports import Connector, capabilities_of

    caps = capabilities_of(DemoConnector)
    assert "patient.read" in caps
    # Not overridden by the demo connector -> must NOT be advertised.
    assert DemoConnector.update_patient is Connector.update_patient
    assert "patient.update" not in caps


async def test_capabilities_endpoint_lists_demo(client):
    r = await client.get("/v1/capabilities")
    ehrs = {c["ehr"] for c in r.json()["connectors"]}
    assert "demo" in ehrs


async def test_unknown_member_id_lists_the_valid_ones(client, auth):
    import uuid as _uuid

    r = await client.get(f"/v1/members/{_uuid.uuid4()}/patients/p-1", headers=auth)
    assert r.status_code == 404
    assert "available" in r.json()["error"]["detail"]


# ── clinical summary: parallel + partial ────────────────────────────────

async def test_summary_returns_all_supported_sections(client, auth, member_id):
    r = await client.get(f"/v1/members/{member_id}/patients/p-1/clinical-summary", headers=auth)
    body = r.json()
    assert r.status_code == 200
    assert set(body["data"]) == {
        "allergies", "medications", "conditions", "vitals", "encounters", "coverages",
    }
    assert body["partial"] == []
    assert body["meta"]["degraded"] is False


async def test_summary_include_filter(client, auth, member_id):
    r = await client.get(f"/v1/members/{member_id}/patients/p-1/clinical-summary?include=allergies,vitals", headers=auth)
    assert set(r.json()["data"]) == {"allergies", "vitals"}


async def test_summary_rejects_unknown_section(client, auth, member_id):
    r = await client.get(f"/v1/members/{member_id}/patients/p-1/clinical-summary?include=horoscope", headers=auth)
    assert r.status_code == 400
    assert r.json()["error"]["type"] == "invalid_request"


async def test_one_failing_section_does_not_kill_the_response(client, auth, member_id, monkeypatch):
    """The isolation guarantee: a section that raises still leaves the rest."""
    from app.connectors.demo import DemoConnector

    async def boom(self, ctx, patient_id, window):
        raise RuntimeError("vendor exploded")

    monkeypatch.setattr(DemoConnector, "read_vitals", boom)
    body = (await client.get(f"/v1/members/{member_id}/patients/p-1/clinical-summary", headers=auth)).json()

    assert "vitals" not in body["data"]
    assert len(body["data"]) == 5           # the other five survived
    assert body["meta"]["degraded"] is True
    assert body["partial"][0]["section"] == "vitals"
    # And the internal message never reaches the caller.
    assert "exploded" not in str(body)


async def test_sections_run_in_parallel_not_serially(client, auth, member_id, monkeypatch):
    """Six sections at 100ms each must take ~100ms, not ~600ms."""
    import asyncio
    import time

    from app.connectors.demo import DemoConnector
    from app.schemas import Page

    async def slow(self, ctx, patient_id, window):
        await asyncio.sleep(0.1)
        return Page(items=[])

    for m in ("read_allergies", "read_medications", "read_conditions",
              "read_vitals", "read_encounters", "read_coverages"):
        monkeypatch.setattr(DemoConnector, m, slow)

    started = time.monotonic()
    await client.get(f"/v1/members/{member_id}/patients/p-1/clinical-summary", headers=auth)
    took = time.monotonic() - started

    assert took < 0.35, f"sections ran serially: {took:.2f}s"


# ── date windows ────────────────────────────────────────────────────────

async def test_window_filters_and_keeps_undated_items(client, auth, member_id):
    from app.schemas import Window

    w = Window(start="2024-01-01", end="2024-12-31")
    assert w.contains("2024-06-01") is True
    assert w.contains("2023-06-01") is False
    assert w.contains("2025-06-01") is False
    # Undated clinical items are never hidden by a date filter.
    assert w.contains(None) is True
    assert Window().contains("1999-01-01") is True


async def test_window_applies_to_a_real_section(client, auth, member_id):
    wide = await client.get(f"/v1/members/{member_id}/patients/p-1/allergies", headers=auth)
    narrow = await client.get(
        f"/v1/members/{member_id}/patients/p-1/allergies?start=2030-01-01&end=2030-12-31",
        headers=auth
    )
    assert len(wide.json()["data"]["items"]) > len(narrow.json()["data"]["items"])


# ── security invariants ─────────────────────────────────────────────────

async def test_secrets_are_encrypted_at_rest():
    from app.core.crypto import EncryptedJSON, decrypt

    col = EncryptedJSON()
    stored = col.process_bind_param({"client_secret": "hunter2"}, None)
    assert "hunter2" not in stored
    assert col.process_result_value(stored, None) == {"client_secret": "hunter2"}
    assert "hunter2" in decrypt(stored)


async def test_wrong_key_fails_closed_rather_than_leaking():
    from app.core.crypto import EncryptedJSON

    col = EncryptedJSON()
    assert col.process_result_value("not-a-valid-token", None) == {}


async def test_api_keys_are_stored_hashed():
    from app.core.crypto import hash_key

    h = hash_key("zbk_secret")
    assert h != "zbk_secret" and len(h) == 64


async def test_unhandled_errors_do_not_leak_internals(client, auth, member_id, monkeypatch):
    from app.connectors.demo import DemoConnector

    async def boom(self, ctx, patient_id):
        raise RuntimeError("connection string postgres://user:pw@host")

    monkeypatch.setattr(DemoConnector, "read_patient", boom)
    r = await client.get(f"/v1/members/{member_id}/patients/p-1", headers=auth)
    assert r.status_code == 500
    assert "postgres://" not in r.text
    assert r.json()["error"]["request_id"]


# ── registry ────────────────────────────────────────────────────────────

async def test_duplicate_connector_registration_is_rejected():
    from app.core.ports import Connector
    from app.core.registry import register

    with pytest.raises(RuntimeError, match="duplicate"):
        @register
        class Clash(Connector):
            ehr = "demo"


async def test_connector_without_a_name_is_rejected():
    from app.core.ports import Connector
    from app.core.registry import register

    with pytest.raises(RuntimeError, match="must set"):
        @register
        class Nameless(Connector):
            pass


async def test_connections_view_is_replaced_by_members(client, auth):
    """The old /v1/connections is gone; /v1/members is the directory."""
    r = await client.get("/v1/members", headers=auth)
    assert r.status_code == 200
    assert r.json()["members"][0]["member_id"]


# ── /v1/members — the operator-facing directory of ids ───────────────

async def test_members_endpoint_reports_resolved_config(client, auth):
    """This endpoint had a stale-variable bug that no test caught. It does now."""
    r = await client.get("/v1/members", headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["organization"].startswith("test-")
    row = body["members"][0]
    for field in ("member_id", "member_name", "connection_id", "ehr", "vendor",
                  "base_url", "identifiers", "operations"):
        assert field in row, f"{field} missing from /v1/members"


async def test_members_endpoint_never_returns_a_credential(client, auth):
    r = await client.get("/v1/members", headers=auth)
    text = r.text.lower()
    for leak in ("client_secret", "secrets_enc", "password", "private_key"):
        assert leak not in text


# ── admin console renders vendor data safely ────────────────────────────

async def test_console_escapes_before_building_markup():
    """The try-it-out console renders vendor JSON as HTML for syntax colours.

    Vendor data is untrusted — a patient name can contain markup — so the
    escape must happen BEFORE any span is inserted, not after.
    """
    import pathlib

    tpl = (pathlib.Path(__file__).parent.parent
           / "app" / "templates" / "member_detail.html").read_text()

    # hl() neutralises angle brackets on the raw JSON, then tokenises.
    escape_at = tpl.index('.replace(/</g,"&lt;")')
    tokenise_at = tpl.index('return json.replace(')
    assert escape_at < tokenise_at, "markup is inserted before escaping"

    # esc() covers attribute contexts too — it is used inside value="…".
    esc_body = tpl[tpl.index("function esc(s)"):tpl.index("function hl(obj)")]
    for ch in ('&amp;', '&lt;', '&gt;', '&quot;', '&#39;'):
        assert ch in esc_body, f"esc() does not produce {ch}"


async def test_console_never_renders_unescaped_interpolation():
    """Any `${...}` written straight into innerHTML must go through esc()."""
    import pathlib
    import re

    tpl = (pathlib.Path(__file__).parent.parent
           / "app" / "templates" / "member_detail.html").read_text()

    # Values that come from the server response, interpolated into markup.
    for field in ("s.name", "s.detail", "d.message"):
        pattern = r"\$\{" + re.escape(field)
        assert not re.search(pattern, tpl), (
            f"{field} is interpolated without esc()")
        assert f"esc({field}" in tpl, f"{field} should be wrapped in esc()"


# ── member health flag, written by Validate ─────────────────────────────

async def test_health_flag_starts_null_not_false():
    """Three states, not two.

    A member that has never been validated is unknown, not unhealthy — showing
    a red 'unhealthy' badge for something nobody has checked is a lie that
    sends people to debug a working connection.
    """
    from app.models import Member

    col = Member.__table__.c.is_healthy
    assert col.nullable is True
    assert col.default is None


async def test_health_flag_is_exposed_on_the_api(client, auth):
    r = await client.get("/v1/members", headers=auth)
    row = r.json()["members"][0]
    assert "is_healthy" in row and "health_checked_at" in row
    assert row["is_healthy"] is None          # nothing validated in a fresh org


async def test_health_message_only_survives_a_failure():
    """A stale failure message next to is_healthy=true would be confusing, so
    success clears it."""
    import inspect

    from app import admin

    src = inspect.getsource(admin.Connectors.member_validate)
    assert "row.health_message = None if ok else" in src


async def test_health_result_invalidates_the_config_cache():
    """The flag is served from the cached bundle, so a write that skipped
    invalidation would keep serving the old value until the TTL expired."""
    import inspect

    from app import admin

    src = inspect.getsource(admin.Connectors.member_validate)
    assert "invalidate_all" in src
    # ...and it must run for BOTH outcomes, not just success.
    assert src.count("await persist(") >= 3


# ── admin templates must survive the host grid ──────────────────────────

def _templates():
    """Every ADMIN page template.

    The rule these are held to — overriding sqladmin's `.row-deck` flex — only
    applies to pages rendered INSIDE sqladmin's shell, so membership is decided
    by whether a file extends that layout. Partials (`_ehr_mark.html`) and
    standalone documents (`home.html`, which ships its own `<html>`) are
    neither, and forcing a fake wrapper into them would be cargo cult.
    """
    import pathlib

    d = pathlib.Path(__file__).parent.parent / "app" / "templates"
    out = {}
    for path in d.glob("*.html"):
        text = path.read_text()
        if 'extends "sqladmin/layout.html"' in text:
            out[path.stem] = text
    return out


async def test_page_wrappers_override_the_row_deck_flex():
    """sqladmin wraps content in `.row.row-deck`, and Tabler turns every column
    inside it into a FLEX ROW:

        .row-deck > [class*=col-] { display:flex; align-items:stretch }

    Its companion rule that restores full width only matches `.card`, so a page
    using custom card classes gets its blocks laid out side by side and shrunk
    to their content. Every top-level wrapper must opt out explicitly.
    """
    for name, html in _templates().items():
        wrapper = html[html.index('class="col-12'):]
        wrapper = wrapper[:wrapper.index('"', 7)]
        assert ("d-block" in wrapper) or ("w-100" in wrapper), (
            f"{name}.html: top-level col-12 does not override row-deck flex")


async def test_no_jinja_tags_inside_style_blocks():
    """A CSS comment mentioning a template tag is parsed as a real tag.

    Writing `/* wraps {%- raw -%}{% block content %}{%- endraw -%} in a row */`
    inside <style> once took the whole page down with
    'Unexpected end of template'.
    """
    import re

    for name, html in _templates().items():
        for block in re.findall(r"<style>(.*?)</style>", html, re.S):
            found = re.findall(r"\{%.*?%\}", block)
            assert not found, f"{name}.html has Jinja tags inside <style>: {found}"


# ── retry classification ────────────────────────────────────────────────

async def test_a_4xx_is_not_retryable():
    """The bug this guards: `UpstreamError` (retryable) was raised for 4xx as
    well as 5xx, despite a comment saying otherwise. One bad patient id then
    fired four identical requests at a two-second vendor and burned the whole
    request deadline — 7.9s to deliver a 400 the vendor answered immediately.
    """
    from app.core import http
    from app.errors import UpstreamError, UpstreamRejected

    assert UpstreamRejected.retryable is False
    assert UpstreamRejected not in http._RETRYABLE
    # 5xx stays retryable — that one really can succeed on a second try.
    assert UpstreamError.retryable is True
    assert UpstreamError in http._RETRYABLE


async def test_each_vendor_status_maps_to_the_right_class():
    import pytest as _pytest

    from app.core.http import _raise_for
    from app.errors import (
        NotFound,
        UpstreamAuthFailed,
        UpstreamError,
        UpstreamRateLimited,
        UpstreamRejected,
        UpstreamUnavailable,
    )

    cases = [
        (400, UpstreamRejected), (409, UpstreamRejected), (422, UpstreamRejected),
        (401, UpstreamAuthFailed), (403, UpstreamAuthFailed),
        (404, NotFound), (429, UpstreamRateLimited),
        (500, UpstreamError), (503, UpstreamUnavailable),
    ]
    for status, expected in cases:
        with _pytest.raises(expected):
            _raise_for(status, {"issue": []}, "https://vendor.example/x")


async def test_retries_stop_when_the_budget_cannot_fit_another_attempt():
    """Otherwise the remaining time is spent on attempts too short to succeed,
    and the caller is told the vendor 'did not respond in 194ms' when it was
    actually given ten seconds."""
    import inspect

    from app.core import http

    src = inspect.getsource(http.request)
    assert "floor_ms" in src
    assert "+ floor_ms > rctx.remaining_ms()" in src
    # And the give-up message names the real budget, not the last slice.
    assert "request budget" in src


async def test_sample_ids_are_only_offered_when_they_are_real():
    """A dropdown of ids that 404 is worse than an empty box — it looks
    authoritative. eCW ids are opaque and practice-scoped, so none are
    published for it; athena's sandbox has a fixed, known set."""
    from app.core.constants import sandbox_samples

    ecw = sandbox_samples("eclinicalworks", "sandbox")
    assert ecw.get("patient_ids") in (None, [])
    assert ecw.get("patient_search")          # a search prefill still helps

    athena = sandbox_samples("athena", "sandbox")
    assert len(athena["patient_ids"]) >= 10
