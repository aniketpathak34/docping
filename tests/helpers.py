"""Builders for Scope/ConnCtx fixtures.

Shared by the connector test modules so the dict shapes cannot drift apart —
a Scope built one way in one file and another way in the next is how a test
passes against a structure production never produces.
"""
from app.security import Scope


def scope(members: dict) -> Scope:
    return Scope(org_id="o", org_name="Org", members=members)


def connection(cid="conn-1", ehr="athena", secrets_enc="", env="sandbox") -> dict:
    return {"connection_id": cid, "ehr": ehr, "label": "app",
            "app_type": "system", "env": env, "auth_kind": "client_credentials",
            "base_url_override": "", "auth_url_override": "",
            "config": {"scope": "app-wide"}, "secrets_enc": secrets_enc}


def member(uuid_, name, practice_id, conn=None, secrets_enc="") -> dict:
    return {"member_id": uuid_, "name": name,
            "config": {"practice_id": practice_id},
            "secrets_enc": secrets_enc, "connection": conn or connection()}
