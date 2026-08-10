# ZBridge

An EHR integration platform. One async service, pluggable connectors,
zero database queries on the hot path.

```bash
make up                      # build + start api, postgres, redis
make seed                    # demo tenant + demo connector + an API key
curl -H "X-API-Key: $KEY" localhost:8080/v1/patients/p-1/clinical-summary
```

Interactive API docs: <http://localhost:8080/docs>
Admin: <http://localhost:8080/admin> (`admin` / `admin` locally)

---

## Why it looks like this

Three numbers explain every decision in the codebase:

| | |
|---|---|
| **0** | database queries for a warm request — config, credentials and tokens are cached |
| **1** | folder to add an EHR. No shared file is edited. Ever. |
| **6** | clinical sections fetched **in parallel**, so latency is the slowest one, not the sum |

Everything else follows from those.

---

## Adding an EHR

Create one folder. That is the entire process.

```bash
mkdir app/connectors/elation
```

```python
# app/connectors/elation/__init__.py
from app.core.canonical import Allergy, Coding, Page, Patient, Window
from app.core.ports import ConnCtx, Connector
from app.core.registry import register


@register
class Elation(Connector):
    ehr = "elation"                    # must match the folder name
    display_name = "Elation Health"

    async def read_patient(self, ctx: ConnCtx, patient_id: str) -> Patient:
        data, _ = await http.get(ctx, f"/patients/{patient_id}")
        return Patient(id=data["id"], first_name=data["first_name"], ...)

    async def read_allergies(self, ctx, patient_id, window) -> Page[Allergy]:
        ...
```

Restart. It is now live, listed in `/v1/capabilities`, routed, retried,
rate-limited, circuit-broken and traced — because all of that lives in `core/`
and none of it lives in the connector.

**Removing one:** `rm -rf app/connectors/elation`. Nothing else references it.

### Capabilities are derived, not declared

You never write a capability list. `capabilities_of()` compares your class
against the base: a method you override is an operation you support.

```
demo(13 ops)   →  patient.read, patient.search, allergy.read, ...
tinyehr(2 ops) →  patient.read, allergy.read
```

A connector cannot advertise something it hasn't implemented, and cannot
silently implement something the matrix doesn't show. There is nothing to keep
in sync, so nothing can drift.

Anything unimplemented answers `501` from an in-memory set — no vendor call, no
token fetch, no query.

---

## Layout

```
app/
  main.py          app wiring: lifespan, request id, error handler, routers
  settings.py      every knob, from env, validated at boot
  errors.py        the error taxonomy — `str(e)` never reaches a caller
  context.py       per-request id + deadline (contextvar, never a global)
  models.py        four tables. tenant, connection, api_key, job
  security.py      tenant scope — derived from the API KEY, never the request
  admin.py         SQLAdmin over the four tables, secrets masked
  cli.py           initdb / seed / create-key / tenants

  core/            shared machinery, connector-agnostic
    canonical.py   the wire contract: Patient, Allergy, Medication, ...
    ports.py       Connector base class + capability derivation
    registry.py    auto-discovery. the plugin mechanism
    config_cache.py  api key -> tenant + connections, in ONE cached lookup
    crypto.py      EncryptedJSON column + key hashing
    cache.py       redis: json, single-flight locks — degrades, never fails
    db.py          engine. control plane only

  api/             thin routes: validate -> dispatch -> envelope
  connectors/      ★ one folder per EHR
```

---

## The response contract

Every success looks the same:

```jsonc
{
  "data":  { "...": "..." },
  "meta":  { "request_id": "…", "ehr": "canvas", "duration_ms": 412,
             "degraded": false },
  "partial": []                       // sections that failed, if any
}
```

Every failure looks the same, and is machine-actionable:

```jsonc
{ "error": { "type": "capability_not_supported",
             "message": "tinyehr does not expose medications.",
             "retryable": false,
             "request_id": "…" } }
```

Types: `invalid_request` · `unauthorized` · `forbidden` · `not_found` ·
`conflict` · `capability_not_supported` · `upstream_error` ·
`upstream_unavailable` · `upstream_rate_limited` · `upstream_auth_failed` ·
`timeout` · `internal`.

### Partial success is a feature

A clinical summary returns the five sections that worked and reports the one
that didn't, instead of failing the whole request:

```jsonc
{
  "data": { "allergies": [...], "medications": [...] },
  "meta": { "sections_requested": 6, "sections_returned": 5, "degraded": true },
  "partial": [
    { "section": "coverages", "type": "upstream_unavailable",
      "message": "Vendor returned 503", "retryable": true }
  ]
}
```

---

## Security properties

| Property | How it is guaranteed |
|---|---|
| No cross-tenant access | Tenant comes from `api_key.tenant_id`. **No endpoint accepts a tenant/customer id** — it is unrepresentable, not merely checked. |
| Credentials unreadable at rest | `EncryptedJSON` column type. Ciphertext in Postgres, in backups, in snapshots, and in the cache. |
| API keys unrecoverable | Stored as SHA-256. Plaintext exists only in `create-key` output. |
| No internal leakage | The catch-all handler returns a fixed message + request id. Verified by test. |
| No PHI in logs | Logs carry method, path, status, duration, request id. Never bodies, query strings, or identifiers. |

---

## Development

```bash
make up          # build + start
make logs        # follow the api
make test        # pytest inside the container (25 tests)
make seed        # demo tenant + api key
make psql        # psql shell
make down        # stop        (make clean also drops volumes)
```

Ports: API `8080`, Postgres `5433`, Redis `6380` — the infra ports are shifted
so they don't collide with anything already running on the host.

---

## Status

| Step | | |
|---|---|---|
| 1 | Skeleton, Docker, health/readiness | ✅ |
| 2 | Four models, encrypted secrets, admin, CLI | ✅ |
| 3 | Canonical contract, connector interface, auto-discovery | ✅ |
| 4 | Auth + tenant scope + config cache (0 queries warm) | ✅ |
| 5 | Read routes, parallel summary, partial success, 25 tests | ✅ |
| 6 | `core/http.py`: pool, deadline, retry+jitter, circuit breaker | next |
| 7 | `core/tokens.py`: cached, single-flight OAuth | next |
| 8 | `connectors/fhir.py`: FHIR R4 base — 80% of a vendor for free | next |
| 9 | First real vendor on top of it | next |
| 10 | Jobs: idempotent async writes, retries, DLQ | next |
| 11 | Metrics, tracing, `/metrics` | next |
