"""Signing keypairs for JWT client assertions, and the JWKS we publish.

SMART Backend Services (eClinicalWorks, Epic, Cerner) authorises a backend app
by public key rather than a shared secret. The correct shape of that exchange:

    1. the bridge generates a keypair; the PRIVATE half never leaves it
    2. the bridge publishes the PUBLIC half at a JWKS URL
    3. you register that URL in the vendor's portal
    4. the vendor fetches it and verifies every assertion we sign

Asking an operator to paste a private key gets that backwards: the secret ends
up in a clipboard, a browser history and a support ticket. Generating it here
means it exists in exactly one place, encrypted, and only the URL is shared.
"""
import base64

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

# RS384 is what the SMART Backend Services guidance specifies, and what eCW,
# Epic and Cerner all accept.
ALGORITHM = "RS384"
KEY_SIZE = 2048


def _b64u(data: bytes) -> str:
    """base64url, unpadded — the encoding JWK requires."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _int_to_b64u(value: int) -> str:
    length = (value.bit_length() + 7) // 8
    return _b64u(value.to_bytes(length, "big"))


def generate_private_pem() -> str:
    """A fresh RSA private key, PEM-encoded. Stored encrypted, never shown."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=KEY_SIZE)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


class InvalidKey(ValueError):
    """A key we will not accept, with a message an operator can act on."""


def validate_private_pem(pem: str) -> str:
    """Check an imported key is one this vendor family can actually use.

    Every rejection here is something that would otherwise surface much later
    as an opaque 401 from the vendor:

      * not a PEM at all — a pasted public key, or a JWKS, or a certificate
      * passphrase-protected — we sign unattended, there is nobody to prompt
      * not RSA — RS384 needs an RSA key; an EC key cannot sign it
      * under 2048 bits — below what certified vendors accept

    Returns the key re-serialised to canonical PKCS#8 PEM, so whatever format
    it arrived in is stored one way.
    """
    text = (pem or "").strip()
    if not text:
        raise InvalidKey("No key content was provided.")
    if "PRIVATE KEY" not in text:
        if "PUBLIC KEY" in text:
            raise InvalidKey(
                "That is a PUBLIC key. Import the PRIVATE half — the public "
                "one is what we publish for you."
            )
        raise InvalidKey(
            "That does not look like a PEM private key. It should begin with "
            "'-----BEGIN PRIVATE KEY-----' or '-----BEGIN RSA PRIVATE KEY-----'."
        )

    try:
        key = serialization.load_pem_private_key(text.encode(), password=None)
    except TypeError as e:
        raise InvalidKey(
            "That key is passphrase-protected. The bridge signs unattended, so "
            "import a key with no passphrase."
        ) from e
    except Exception as e:
        raise InvalidKey(f"The key could not be read: {e}") from e

    if not isinstance(key, rsa.RSAPrivateKey):
        raise InvalidKey(
            f"{ALGORITHM} requires an RSA key; this one is "
            f"{type(key).__name__.replace('_', '')}."
        )
    if key.key_size < 2048:
        raise InvalidKey(
            f"The key is {key.key_size} bits. Vendors require at least 2048."
        )

    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def _load(private_pem: str):
    if isinstance(private_pem, str):
        private_pem = private_pem.encode()
    return serialization.load_pem_private_key(private_pem, password=None)


def thumbprint(private_pem: str) -> str:
    """RFC 7638 JWK thumbprint — a stable `kid` derived from the key itself.

    Deriving it beats storing a random id: the same key always yields the same
    kid, so a JWKS and an assertion header can never disagree.
    """
    numbers = _load(private_pem).public_key().public_numbers()
    # RFC 7638 requires exactly these members, in lexicographic order, with no
    # whitespace. Any deviation produces a different — wrong — thumbprint.
    canonical = (
        '{"e":"%s","kty":"RSA","n":"%s"}'
        % (_int_to_b64u(numbers.e), _int_to_b64u(numbers.n))
    ).encode()
    digest = hashes.Hash(hashes.SHA256())
    digest.update(canonical)
    return _b64u(digest.finalize())


def public_jwk(private_pem: str) -> dict:
    """The public half as a JWK, ready to publish."""
    numbers = _load(private_pem).public_key().public_numbers()
    return {
        "kty": "RSA",
        "use": "sig",
        "alg": ALGORITHM,
        "kid": thumbprint(private_pem),
        "n": _int_to_b64u(numbers.n),
        "e": _int_to_b64u(numbers.e),
    }


def jwks(*private_pems: str) -> dict:
    """A JWKS document.

    Takes several keys because rotation needs an overlap: publish the new key
    alongside the old one, let the vendor pick up the change, then retire the
    old. A single-key JWKS forces a hard cutover and a window of 401s.
    """
    return {"keys": [public_jwk(pem) for pem in private_pems if pem]}
