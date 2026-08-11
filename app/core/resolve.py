"""Build a ConnCtx from an organisation + connector + member.

There are two callers with two different inputs and they must not drift:

  * the API path, which has cached plain dicts (no database)
  * the admin path, which has ORM rows

So the assembly lives here, once, and both hand it the same dict shape. A bug
in resolution can never affect one path and not the other.
"""
from app.core.config_cache import decrypt_secrets
from app.core.constants import UnknownEHR, urls_for
from app.core.ports import ConnCtx
from app.errors import InvalidRequest


def build_ctx(*, org_id: str, org_name: str,
              connection: dict, member: dict) -> ConnCtx:
    """Assemble the context a connector runs against.

    `connection` and `member` are plain dicts — see `config_cache` for the
    shape. Secrets arrive encrypted and are decrypted here, at the point of
    use, never earlier.
    """
    # URLs come from constants.py, never from a request or the database.
    # The environment is the CONNECTION's — those credentials authenticate
    # against exactly one of them.
    app_type = connection.get("app_type") or "system"
    env = "production" if connection.get("env") == "production" else "sandbox"
    try:
        vendor = urls_for(connection["ehr"], app_type, env)
    except UnknownEHR as e:
        raise InvalidRequest(str(e), ehr=connection["ehr"]) from e

    # Member config layers ON TOP of the connector's: the connector knows what
    # the application knows (scope, api version), the member knows what the
    # practice knows (practice_id, department).
    config = {**(connection.get("config") or {}), **(member.get("config") or {})}
    config.setdefault("app_type", app_type)
    config.setdefault("env", env)

    # Several vendors publish per-tenant hosts and record them with a
    # {tenant} placeholder — Canvas (fumage-{tenant}), Cerner, ModMed,
    # Greenway, Cerbo, Unity, Practice Fusion, MEDHOST. The tenant is a
    # MEMBER-level fact, so substitute it here rather than storing eight
    # different resolved URLs per customer.
    tenant = str(config.get("tenant") or config.get("practice_id") or "")

    def _host(url: str) -> str:
        if "{tenant}" not in url:
            return url
        if not tenant:
            raise InvalidRequest(
                f"{connection['ehr']} needs a tenant to build its URL. "
                "Set `tenant` (or practice_id) on the member.",
                ehr=connection["ehr"], member_id=member.get("member_id"),
            )
        return url.replace("{tenant}", tenant)

    # Credentials come from the connector. A member overlays them only for the
    # rare vendor issuing per-practice credentials — normally this is empty and
    # every member on the app shares one token.
    member_secrets = decrypt_secrets(member.get("secrets_enc", ""))
    secrets = {**decrypt_secrets(connection.get("secrets_enc", "")), **member_secrets}

    return ConnCtx(
        org_id=org_id,
        org_name=org_name,
        member_id=member["member_id"],
        member_name=member["name"],
        connection_id=connection["connection_id"],
        connection_label=connection.get("label", ""),
        ehr=connection["ehr"],
        app_type=app_type,
        env=env,
        practice_id=str(config.get("practice_id") or ""),
        # An override is honoured only when explicitly set (private host or
        # proxy). Empty means "use the vendor fact".
        base_url=_host(connection.get("base_url_override") or vendor["base_url"]),
        auth_url=_host(connection.get("auth_url_override") or vendor["auth_url"]),
        auth_kind=connection["auth_kind"],
        config=config,
        secrets=secrets,
        has_member_secrets=bool(member_secrets),
    )
