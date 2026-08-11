"""A stand-in that speaks eClinicalWorks' actual protocol.

This is a mock of the VENDOR, not of our code, so every layer is exercised for
real. In particular it **verifies the JWT client assertion's signature** with
the registered public key — the whole point of SMART Backend Services is that
there is no shared secret, and a stub that skipped verification would let a
broken signing path pass unnoticed.

It enforces:
  * grant_type=client_credentials with a jwt-bearer client_assertion
  * RS384 signature, `iss`/`sub` = client_id, `aud` = this token endpoint
  * expiry (so an unsigned or stale assertion is rejected)
  * Bearer token on every FHIR call
  * practice-scoped paths: /{practice_id}/Patient[/{id}]
  * FHIR R4 responses: a Patient resource, or a searchset Bundle

Swapping it for the real eCW sandbox is a credential change and nothing else.
"""
import os

import httpx
import jwt
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="eClinicalWorks (protocol stub)")

CLIENT_ID = "ecw-demo-client"
PRACTICE_IDS = {"ECW-PRACTICE-1", "ECW-PRACTICE-2"}
TOKEN = "ecw_access_token_xyz789"
AUDIENCE = "http://ecw-stub:9001/oauth/oauth2/token"

# The registered JWKS URL, exactly as a real eCW app registration holds it.
# The stub FETCHES our public keys from the bridge rather than being handed a
# PEM — that is the flow being proven, so shortcutting it would prove nothing.
JWKS_URL = os.environ.get("ZBRIDGE_JWKS_URL", "")

# ── FHIR R4 patients, shaped exactly as eCW returns them ────────────────
_PEOPLE = [
    ("ecw-pat-001", "Eleanor", "Whitfield", "1962-04-18", "female"),
    ("ecw-pat-002", "Marcus", "Delgado", "1979-11-30", "male"),
    ("ecw-pat-003", "Anika", "Sørensen", "1988-02-09", "female"),
    ("ecw-pat-004", "Theodore", "Kimura", "1955-07-25", "male"),
    ("ecw-pat-005", "Fatima", "Al-Rashid", "1994-09-14", "female"),
    ("ecw-pat-006", "Gabriel", "Nwosu", "1971-01-03", "male"),
    ("ecw-pat-007", "Rosalind", "Achebe", "2003-06-22", "female"),
    ("ecw-pat-008", "Henrik", "Lindqvist", "1948-12-11", "male"),
    ("ecw-pat-009", "Mei-Ling", "Chen", "1986-03-27", "female"),
    ("ecw-pat-010", "Oscar", "Beaumont", "1990-08-05", "male"),
    ("ecw-pat-011", "Delphine", "Roux", "1967-05-19", "female"),
    ("ecw-pat-012", "Sebastian", "Vance", "1982-10-08", "male"),
]


def _patient(pid, given, family, dob, gender) -> dict:
    n = int(pid.split("-")[-1])
    return {
        "resourceType": "Patient",
        "id": pid,
        "active": True,
        "identifier": [
            # eCW commonly omits the type.coding "MR" marker and names the
            # system instead — the exact quirk mapping.py compensates for.
            {"system": "urn:oid:2.16.840.1.113883.3.7204.1.4.1.1.mrn",
             "value": f"MRN{n:05d}"},
            {"system": "urn:ietf:rfc:3986", "value": pid},
        ],
        "name": [
            {"use": "official", "family": family, "given": [given]},
            {"use": "nickname", "family": family, "given": [given[:3]]},
        ],
        "telecom": [
            {"system": "phone", "value": f"508555{n:04d}", "use": "home"},
            {"system": "phone", "value": f"617555{n:04d}", "use": "mobile"},
            {"system": "email", "value": f"{given.lower()}.{family.lower()}@example.com"},
        ],
        "gender": gender,
        "birthDate": dob,
        "address": [{
            "use": "home", "line": [f"{n * 7} Commonwealth Ave"],
            "city": "Westborough", "state": "MA", "postalCode": f"015{n:02d}",
        }],
    }


PATIENTS = {p[0]: _patient(*p) for p in _PEOPLE}


@app.post("/oauth/oauth2/token")
async def token(request: Request):
    form = await request.form()
    if form.get("grant_type") != "client_credentials":
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)
    if form.get("client_assertion_type") != \
            "urn:ietf:params:oauth:client-assertion-type:jwt-bearer":
        return JSONResponse({"error": "invalid_client",
                             "error_description": "client assertion required"},
                            status_code=401)

    assertion = form.get("client_assertion") or ""
    if not JWKS_URL:
        return JSONResponse({"error": "invalid_client",
                             "error_description": "no JWKS URL registered for this app"},
                            status_code=401)
    try:
        # Fetch the app's published keys and pick the one the assertion names
        # in its `kid` header — the same thing a real vendor does.
        async with httpx.AsyncClient(timeout=5) as client:
            document = (await client.get(JWKS_URL)).json()
        key_set = jwt.PyJWKSet.from_dict(document)
        kid = jwt.get_unverified_header(assertion).get("kid")
        signing_key = next((k for k in key_set.keys if k.key_id == kid), None)
        if signing_key is None:
            raise jwt.PyJWTError(f"no key {kid!r} in the published JWKS")
        claims = jwt.decode(assertion, signing_key.key, algorithms=["RS384"],
                            audience=AUDIENCE)
    except jwt.PyJWTError as e:
        return JSONResponse({"error": "invalid_client",
                             "error_description": f"assertion rejected: {e}"},
                            status_code=401)
    except Exception as e:
        return JSONResponse({"error": "invalid_client",
                             "error_description": f"could not fetch JWKS: {e}"},
                            status_code=401)

    if claims.get("iss") != CLIENT_ID or claims.get("sub") != CLIENT_ID:
        return JSONResponse({"error": "invalid_client",
                             "error_description": "iss/sub must be the client id"},
                            status_code=401)

    return {"access_token": TOKEN, "token_type": "Bearer", "expires_in": 3600,
            "scope": form.get("scope", "")}


def _auth(header: str | None) -> None:
    if header != f"Bearer {TOKEN}":
        raise HTTPException(401, "invalid or expired token")


def _practice(pid: str) -> None:
    if pid not in PRACTICE_IDS:
        raise HTTPException(403, "practice not authorised for this application")


@app.get("/{practice_id}/Patient/{patient_id}")
async def read(practice_id: str, patient_id: str,
               authorization: str | None = Header(default=None)):
    _auth(authorization)
    _practice(practice_id)
    row = PATIENTS.get(patient_id)
    if not row:
        # FHIR servers answer a missing read with an OperationOutcome.
        raise HTTPException(404, "patient not found")
    return row


@app.get("/{practice_id}/Patient")
async def search(practice_id: str, authorization: str | None = Header(default=None),
                 name: str | None = None, birthdate: str | None = None,
                 identifier: str | None = None, email: str | None = None,
                 phone: str | None = None, _count: int = 25):
    _auth(authorization)
    _practice(practice_id)

    hits = list(PATIENTS.values())
    if name:
        needle = name.lower()
        hits = [p for p in hits
                if any(t in needle or needle in t for t in (
                    p["name"][0]["family"].lower(),
                    p["name"][0]["given"][0].lower()))]
    if birthdate:
        hits = [p for p in hits if p["birthDate"] == birthdate]
    if identifier:
        hits = [p for p in hits
                if any(i["value"] == identifier for i in p["identifier"])]
    if email:
        hits = [p for p in hits if any(
            t["system"] == "email" and t["value"] == email for t in p["telecom"])]
    if phone:
        hits = [p for p in hits if any(
            t["system"] == "phone" and t["value"] == phone for t in p["telecom"])]

    hits = hits[:_count]
    return {
        "resourceType": "Bundle", "type": "searchset", "total": len(hits),
        "entry": [{"fullUrl": f"Patient/{p['id']}", "resource": p} for p in hits],
    }


@app.get("/healthz")
async def healthz():
    return {"ok": True}
