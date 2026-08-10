"""EHR endpoint registry — vendor facts, in code.

A vendor's base URL, token URL and authorize URL are FACTS about that vendor.
They are identical for every tenant, they change only when the vendor changes
them, and they must be reviewable in a diff. So they live here — never in a
request payload, and never as free text a customer types into a database field.

What IS per-tenant stays per-tenant, in `connection.secrets` / `connection.config`:
    client_id, client_secret, practice_id, scope overrides.

Resolution is `(ehr, app_type, env)`:

    urls_for("athena", "system", "sandbox")
      -> {"base_url": "https://api.preview.platform.athenahealth.com",
          "auth_url":  "https://api.preview.platform.athenahealth.com/oauth2/v1/token", ...}

Adding a vendor's endpoints is a pull request, which is exactly the review gate
a production URL deserves.
"""
from typing import Literal

AppType = Literal["system", "provider", "patient"]
Env = Literal["sandbox", "production"]


# ── the registry ────────────────────────────────────────────────────────
# Shape per EHR:
#   { app_type: { env: {base_url, auth_url, authorize_url?, scope?, auth_style?} } }
#
# `auth_style` tells the token service how this vendor wants credentials:
#   "basic"  -> client_id/secret in an HTTP Basic header (Athena, Epic)
#   "post"   -> client_id/secret in the form body (Canvas, Cerner)

# Fields are declared at TWO levels, because they change at two different rates:
#
#   connection_fields  the EHR *application* — client_id, client_secret.
#                      Registered once with the vendor, shared by every practice
#                      on it. Entered ONCE.
#
#   member_fields      the individual practice — practice_id, department, site id.
#                      Entered per member, on top of an existing connector.
#
# Onboarding practice #37 means typing one box, not re-pasting a client secret.
# It also means all 37 share ONE cached OAuth token, because the token belongs
# to the application, not the practice.
#
# secret=True -> stored encrypted; anything else -> plain config.

EHR_REGISTRY: dict[str, dict] = {
    "athena": {
        "display_name": "athenahealth",
        # Registered once with athenahealth. Shared by every practice.
        "connection_fields": [
            {"name": "client_id", "label": "Client ID", "secret": True,
             "required": True,
             "help": "From the athenahealth developer portal, your app's Client ID."},
            {"name": "client_secret", "label": "Client Secret", "secret": True,
             "required": True, "input": "password",
             "help": "Stored encrypted. Never shown again after saving."},
        ],
        # Per clinic. This is the ONLY thing you type when onboarding a member.
        "member_fields": [
            {"name": "practice_id", "label": "Practice ID", "secret": False,
             "required": True, "placeholder": "195900",
             "help": "athenaNet practice id. Prefixes every API path: /v1/{practice_id}/..."},
        ],
        # Known-good values for the SANDBOX only, used to prefill the admin's
        # "Try it out" console. Sandbox test data is a vendor fact like any
        # other, so it lives here rather than being retyped by every operator.
        #
        # These match the bundled protocol stub. Replace them with the patient
        # ids from your own athenahealth preview practice once you have real
        # credentials — nothing else needs to change.
        "sandbox_samples": {
            "patient_ids": [
                "12345", "67890", "20001", "20002", "20003", "20004",
                "20005", "20006", "20007", "20008", "20009", "20010",
            ],
            "patient_search": {
                "last_name": "Gonzalez", "first_name": "Maria", "dob": "1988-03-14",
            },
        },
        "system": {
            "sandbox": {
                "base_url": "https://api.preview.platform.athenahealth.com",
                "auth_url": "https://api.preview.platform.athenahealth.com/oauth2/v1/token",
                "scope": "athena/service/Athenanet.MDP.*",
                "auth_style": "basic",
            },
            "production": {
                "base_url": "https://api.platform.athenahealth.com",
                "auth_url": "https://api.platform.athenahealth.com/oauth2/v1/token",
                "scope": "athena/service/Athenanet.MDP.*",
                "auth_style": "basic",
            },
        },
        "provider": {
            "sandbox": {
                "base_url": "https://api.preview.platform.athenahealth.com",
                "auth_url": "https://myidentity-support.platform.athenahealth.com/oauth2/v1/token",
                "authorize_url": "https://myidentity-support.platform.athenahealth.com/oauth2/v1/authorize",
                "scope": "athena/service/Athenanet.MDP.* openid profile offline_access",
                "auth_style": "basic",
            },
            "production": {
                "base_url": "https://api.platform.athenahealth.com",
                "auth_url": "https://myidentity.platform.athenahealth.com/oauth2/v1/token",
                "authorize_url": "https://myidentity.platform.athenahealth.com/oauth2/v1/authorize",
                "scope": "athena/service/Athenanet.MDP.* openid profile offline_access",
                "auth_style": "basic",
            },
        },
    },

    # The credential-free connector used by tests. No network, so no URLs.
    "demo": {
        "display_name": "Demo EHR",
        "connection_fields": [],   # nothing to enter — that is the point of it
        "member_fields": [],
        # The demo connector synthesises a patient for ANY id, so these are
        # just convenient starting points.
        "sandbox_samples": {
            "patient_ids": [f"demo-{i:03d}" for i in range(1, 13)],
            "patient_search": {"last_name": "Hopper", "first_name": "Grace"},
        },
        "system": {
            "sandbox": {"base_url": "", "auth_url": "", "auth_style": "none"},
            "production": {"base_url": "", "auth_url": "", "auth_style": "none"},
        },
    },
}


class UnknownEHR(KeyError):
    pass


def urls_for(ehr: str, app_type: str = "system", env: str = "sandbox") -> dict:
    """Resolve a vendor's endpoints. Raises rather than silently returning ''.

    A missing entry is a configuration bug that must surface at connection
    setup, not as a request to `https://None/v1/...` three layers down.
    """
    vendor = EHR_REGISTRY.get(ehr)
    if vendor is None:
        raise UnknownEHR(
            f"{ehr!r} has no entry in constants.EHR_REGISTRY "
            f"(known: {', '.join(sorted(k for k in EHR_REGISTRY))})"
        )
    by_env = vendor.get(app_type)
    if by_env is None:
        raise UnknownEHR(
            f"{ehr!r} has no {app_type!r} app type "
            f"(has: {', '.join(k for k in vendor if k != 'display_name')})"
        )
    urls = by_env.get(env)
    if urls is None:
        raise UnknownEHR(f"{ehr!r}/{app_type!r} has no {env!r} environment")
    return urls


RESERVED = {"display_name", "connection_fields", "member_fields",
            "sandbox_samples"}


def connection_fields(ehr: str) -> list[dict]:
    """App-level fields — entered once, when the EHR app is registered."""
    return EHR_REGISTRY.get(ehr, {}).get("connection_fields", [])


def member_fields(ehr: str) -> list[dict]:
    """Per-member fields — the only thing typed when onboarding a practice."""
    return EHR_REGISTRY.get(ehr, {}).get("member_fields", [])


def fields_for(ehr: str, level: str = "connection") -> list[dict]:
    return connection_fields(ehr) if level == "connection" else member_fields(ehr)


def split_fields(ehr: str, values: dict, level: str = "connection") -> tuple[dict, dict]:
    """Split submitted values into (config, secrets) using the spec.

    A field's destination is declared once, in the spec — so a credential can
    never accidentally land in the non-encrypted `config` column, and a field
    from the wrong level is ignored rather than silently stored.
    """
    config, secrets = {}, {}
    by_name = {f["name"]: f for f in fields_for(ehr, level)}
    for name, value in values.items():
        spec = by_name.get(name)
        if spec is None or value in (None, ""):
            continue
        (secrets if spec.get("secret") else config)[name] = value
    return config, secrets


def sandbox_samples(ehr: str, env: str) -> dict:
    """Prefill values for the admin's try-it-out console.

    Returns {} for anything other than sandbox. That is a safety rule, not an
    oversight: a production console must never be pre-loaded with identifiers,
    because a half-remembered sample id typed against a live practice is a real
    patient's chart.
    """
    if env != "sandbox":
        return {}
    return EHR_REGISTRY.get(ehr, {}).get("sandbox_samples", {})


def display_name(ehr: str) -> str:
    return EHR_REGISTRY.get(ehr, {}).get("display_name", ehr)


def known_ehrs() -> list[str]:
    return sorted(EHR_REGISTRY)


def app_types(ehr: str) -> list[str]:
    """The app types this vendor actually offers — the dropdown's options."""
    vendor = EHR_REGISTRY.get(ehr, {})
    return sorted(k for k in vendor if k not in RESERVED)


def envs_for(ehr: str, app_type: str) -> list[str]:
    """The environments configured for this vendor/app type."""
    return sorted((EHR_REGISTRY.get(ehr, {}).get(app_type) or {}))


APP_TYPE_LABELS = {
    "system": "System (backend, client_credentials)",
    "provider": "Provider (user login, authorization_code)",
    "patient": "Patient (patient login, authorization_code)",
}

ENV_LABELS = {"sandbox": "Sandbox / Preview", "production": "Production"}
