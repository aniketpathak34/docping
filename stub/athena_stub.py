"""A stand-in that speaks athenahealth's ACTUAL wire protocol.

This is not a mock of our code — it is a mock of *Athena*. It enforces the same
things the real API does, so every layer of ZBridge is exercised for real:

  * the token endpoint requires HTTP **Basic** auth (client_id:client_secret)
    and `grant_type=client_credentials`
  * API calls require `Authorization: Bearer <token>` — a wrong token is a 401
  * paths are practice-scoped: /v1/{practiceid}/patients/...
  * a single-patient read returns a JSON **array**
  * dates are MM/DD/YYYY, sex is M/F

Swapping this for the real preview sandbox is a credential change and nothing
else: clear the connection's base_url_override / auth_url_override and the URLs
come straight from core/constants.py.
"""
import base64

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="athenahealth (protocol stub)")

CLIENT_ID, CLIENT_SECRET = "athena-demo-client", "athena-demo-secret"
PRACTICES = {"195900", "195901"}   # one app, two practices
TOKEN = "athena_access_token_abc123"

# Athena-shaped records, exactly as the vendor returns them.
PATIENTS = {
    "12345": {
        "patientid": "12345", "firstname": "Maria", "lastname": "Gonzalez",
        "dob": "03/14/1988", "sex": "F", "status": "active",
        "homephone": "5085551234", "mobilephone": "5085559876",
        "email": "maria.gonzalez@example.com", "address1": "42 Beacon St",
        "city": "Boston", "state": "MA", "zip": "02108",
    },
    "67890": {
        "patientid": "67890", "firstname": "James", "lastname": "Okafor",
        "dob": "11/02/1975", "sex": "M", "status": "active",
        "homephone": "6175553311", "mobilephone": "6175554422",
        "email": "j.okafor@example.com", "address1": "9 Harbor Way",
        "city": "Cambridge", "state": "MA", "zip": "02139",
    },
}

# A realistic sandbox has more than two charts. These back the patient-id
# dropdown in the admin console (see constants.EHR_REGISTRY athena
# sandbox_samples) so every option in it actually resolves.
_MORE = [
    ("20001", "Aisha", "Rahman", "07/22/1991", "F"),
    ("20002", "Daniel", "Okonkwo", "01/09/1968", "M"),
    ("20003", "Priya", "Venkatesan", "12/03/1985", "F"),
    ("20004", "Tomas", "Alvarez", "05/17/1979", "M"),
    ("20005", "Ingrid", "Larsen", "09/28/1954", "F"),
    ("20006", "Kwame", "Boateng", "03/02/2001", "M"),
    ("20007", "Yuki", "Tanaka", "11/11/1996", "F"),
    ("20008", "Samuel", "Fitzgerald", "06/30/1943", "M"),
    ("20009", "Leila", "Haddad", "02/14/1988", "F"),
    ("20010", "Owen", "MacGregor", "08/05/1972", "M"),
    # A hostile-looking name, on purpose: the admin console renders vendor data
    # as HTML, so this proves it is escaped rather than executed.
    ("20011", "<script>alert(1)</script>", "O'Brien\"", "04/01/1990", "F"),
]
for _pid, _first, _last, _dob, _sex in _MORE:
    PATIENTS[_pid] = {
        "patientid": _pid, "firstname": _first, "lastname": _last,
        "dob": _dob, "sex": _sex, "status": "active",
        "homephone": f"617555{_pid}", "mobilephone": f"857555{_pid}",
        "email": f"{_first.lower()}.{_last.lower()}@example.com",
        "address1": f"{int(_pid) % 900 + 10} Sandbox Ave",
        "city": "Boston", "state": "MA", "zip": "02110",
    }


@app.post("/oauth2/v1/token")
async def token(request: Request, authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Basic "):
        raise HTTPException(401, "Basic credentials required")
    decoded = base64.b64decode(authorization[6:]).decode()
    if decoded != f"{CLIENT_ID}:{CLIENT_SECRET}":
        return JSONResponse({"error": "invalid_client"}, status_code=401)

    form = await request.form()
    if form.get("grant_type") != "client_credentials":
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    return {
        "access_token": TOKEN, "token_type": "Bearer", "expires_in": 3600,
        "scope": form.get("scope", ""),
    }


def _auth(header: str | None) -> None:
    if header != f"Bearer {TOKEN}":
        raise HTTPException(401, "invalid or expired token")


@app.get("/v1/{practiceid}/patients/{patientid}")
async def read(practiceid: str, patientid: str,
               authorization: str | None = Header(default=None)):
    _auth(authorization)
    if practiceid not in PRACTICES:
        raise HTTPException(403, "practice not authorised")
    row = PATIENTS.get(patientid)
    # Same patient id lives in both practices with different data, so the
    # response proves WHICH practice served the call.
    if row:
        row = {**row, "practiceid": practiceid,
               "lastname": row["lastname"] + ("" if practiceid == "195900" else "-Riverside")}
    if not row:
        raise HTTPException(404, "patient not found")
    return [row]          # ← Athena returns an ARRAY for a single read


@app.get("/v1/{practiceid}/patients")
async def search(practiceid: str, authorization: str | None = Header(default=None),
                 firstname: str | None = None, lastname: str | None = None,
                 dob: str | None = None, limit: int = 25):
    _auth(authorization)
    if practiceid not in PRACTICES:
        raise HTTPException(403, "practice not authorised")
    if not (firstname or lastname or dob):
        raise HTTPException(400, "at least one search parameter is required")

    hits = [
        p for p in PATIENTS.values()
        if (not firstname or p["firstname"].lower().startswith(firstname.lower()))
        and (not lastname or p["lastname"].lower().startswith(lastname.lower()))
        and (not dob or p["dob"] == dob)
    ]
    return {"patients": hits[:limit], "totalcount": len(hits)}


@app.get("/healthz")
async def healthz():
    return {"ok": True}
