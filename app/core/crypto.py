"""Encryption for credentials at rest.

Vendor client secrets, passwords and private keys are encrypted before they
touch Postgres, so they are not readable in the database, in a backup, in an
RDS snapshot, or in the admin UI.

`EncryptedJSON` is a SQLAlchemy column type: assign a dict, read a dict, and
the ciphertext handling is invisible to every caller. There is no way to
accidentally store one of these in plaintext.

Production note: derive the key from KMS/Vault rather than SECRET_KEY. The
column type does not change — only `_fernet()` does.
"""
import base64
import hashlib

import orjson
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from app.settings import settings


def _fernet() -> Fernet:
    # A Fernet key is 32 url-safe base64 bytes; SECRET_KEY is free-form text,
    # so hash it to the right shape deterministically.
    digest = hashlib.sha256(settings.secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


class EncryptedJSON(TypeDecorator):
    """A JSON column whose contents are encrypted at rest."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return encrypt(orjson.dumps(value).decode())

    def process_result_value(self, value, dialect):
        if not value:
            return {}
        try:
            return orjson.loads(decrypt(value))
        except (InvalidToken, ValueError):
            # Wrong SECRET_KEY, or a row written before encryption existed.
            # Fail closed: no secrets rather than a crash or a plaintext leak.
            return {}


def hash_key(plaintext: str) -> str:
    """API keys are stored hashed — a database leak must not yield live keys."""
    return hashlib.sha256(plaintext.encode()).hexdigest()
