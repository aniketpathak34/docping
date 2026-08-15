# ZBridge — EHR Integration Platform

One async service. One plugin folder. Zero-to-one query per request.

---

## 1. The whole idea in one page

An EHR bridge is a **protocol translator**. Everything it does is:

```
canonical request  →  pick vendor  →  get token  →  call vendor  →  map to canonical  →  return
```

So the architecture is exactly six pieces, and nothing else:

| Piece | File | Job |
|---|---|---|
| **Contract** | `core/canonical.py` | The one data shape everyone speaks |
| **Interface** | `core/ports.py` | What a connector must implement |
| **Registry** | `core/registry.py` | Finds connectors. Drop a folder = new EHR |
| **Transport** | `core/http.py` | Pool, timeout, retry, circuit breaker — written once |
| **Tokens** | `core/tokens.py` | Cached, single-flight, never duplicated |
| **Routes** | `api/*.py` | Thin. Validate → dispatch → return |

A connector is a **folder**. Add it, it's live. Delete it, it's gone.
No registration lists, no if/elif chains, no edits to shared code. Ever.

---

## 2. Design rules (non-negotiable)

1. **One query per request, usually zero.** Tenant config is cached in Redis.
   The ORM is *not* on the hot path. The database serves the admin panel and
   cache misses — nothing else.
2. **No blocking I/O.** Everything is `async`. One pod handles thousands of
   concurrent vendor calls because they are all just waiting on sockets.
3. **Tenant comes from the token, never the body.** Structurally impossible to
   read another tenant's data.
4. **A connector never writes shared code.** If adding an EHR requires touching
   a file outside its own folder, the design failed.
5. **Every vendor call goes through `core/http.py`.** Timeout, retry, and
   breaker are not optional and not per-connector.
6. **No PHI in logs. Ever.** Structured logs carry IDs and durations only.
7. **Fail one section, not the whole response.** A partial answer beats a 500.

---

## 3. Folder map — every folder, every file

```
zbridge/
├── docker-compose.yml        api + postgres + redis. `make up` and it runs.
├── Dockerfile                python:3.12-slim, non-root, no build tools at runtime
├── Makefile                  up / down / logs / test / shell / fmt
├── pytest.ini                pytest rootdir — must stay here
├── .env.example              every knob, documented
│
├── requirements/
│   ├── base.txt              runtime packages. Deliberately small.
│   └── dev.txt               test tooling, layered on base
│
├── docs/                     this file and anything else long-form
├── .local/                   local-only scratch (saved API keys). Gitignored.
│
├── app/
│   ├── main.py               FastAPI app. Lifespan opens the pools, mounts
│   │                         routers + admin, installs the error handler.
│   ├── settings.py           One Settings object from env. Validated at boot —
│   │                         the app refuses to start misconfigured.
│   ├── errors.py             Typed error taxonomy → HTTP. No `str(e)` ever
│   │                         reaches a caller.
│   ├── context.py            RequestCtx in a contextvar: request_id, tenant_id,
│   │                         deadline. Never a global list.
│   ├── models.py             FOUR tables. tenant, connection, api_key, job.
│   ├── schemas/              EVERY Pydantic model, laid out by DOMAIN and
│   │                         the only place they are defined. Import from
│   │                         the package: `from app.schemas import Patient`.
│   │   ├── base.py           AbstractSchema, ResponseMeta, ErrorResponse,
│   │   │                     Envelope — the transport + response contract
│   │   ├── common.py         Coding, Page, Window (cross-domain)
│   │   ├── registry.py       action key -> request schema, validated at the
│   │   │                     edge before any connector runs
│   │   ├── patient/          read.py  create.py  update.py
│   │   ├── clinical/         allergy condition medication vital encounter
│   │   ├── billing/          coverage.py
│   │   ├── appointments/     appointment.py
│   │   └── administration/   provider.py
│   ├── middleware/
│   │   └── api_log.py        one `api_log` row per API call — queryable
│   │                         history, not stdout
│   ├── security.py           API-key/JWT verify → TenantScope dependency.
│   ├── admin.py              SQLAdmin. CRUD for the four tables, secrets masked.
│   │
│   ├── core/                 Shared machinery. Connector-agnostic. ~600 lines total.
│   │   ├── db.py             Async engine + session factory. Control plane only.
│   │   ├── cache.py          Redis: json get/set, single-flight lock, TTLs.
│   │   ├── config_cache.py   tenant+connection bundle, cached 300s. THE query saver.
│   │   ├── http.py           AsyncHTTP: shared pool, deadline, retry+jitter,
│   │   │                     per-vendor circuit breaker, per-vendor concurrency cap.
│   │   ├── tokens.py         get_token(conn) → Redis hit, or single-flight refresh.
│   │   ├── registry.py       Walks connectors/, imports, builds {name: class}.
│   │   ├── ports.py          class Connector — the interface. ~20 methods, all optional.
│   │   └── canonical.py      Patient, Allergy, Medication, Condition, Vital,
│   │                         Encounter, Appointment, Coverage. Flat. Boring. Stable.
│   │
│   ├── api/
│   │   ├── system.py         /healthz /readyz /v1/capabilities
│   │   ├── patients.py       search, read, create, update
│   │   ├── clinical.py       allergies, medications, conditions, vitals, encounters
│   │   ├── scheduling.py     appointments, slots, providers
│   │   └── jobs.py           async write submit/status
│   │
│   └── connectors/           ★ THE PLUGIN FOLDER — the only place vendors exist
│       ├── __init__.py       autodiscovery: import every subpackage
│       ├── fhir.py           FhirConnector base. Any FHIR R4 vendor inherits and
│       │                     gets 80% for free. Overriding = only the quirks.
│       ├── demo/             A fake EHR. No credentials. Makes tests hermetic.
│       └── canvas/           Real vendor. ~150 lines because fhir.py does the rest.
│
└── tests/                    Golden-payload tests. Fixtures in, canonical out.
```

---

## 4. Data model — four tables, and why not more

```
tenant ──< connection        a tenant has N EHR connections
   │
   └────< api_key            how a caller proves who they are
   │
   └────< job                async writes (idempotent)
```

### `tenant`
| Column | Type | Note |
|---|---|---|
| `id` | uuid PK | |
| `name` | text | |
| `env` | text | sandbox / production |
| `active` | bool | kill switch |

### `connection` — replaces a 25-nullable-column table
| Column | Type | Note |
|---|---|---|
| `id` | uuid PK | |
| `tenant_id` | uuid FK | indexed |
| `ehr` | text | canonical key, **no aliases** — `canvas`, not `canvas/canvasmedical/Canvas` |
| `label` | text | human name |
| `base_url` | text | FHIR/API host |
| `auth_url` | text | token host |
| `auth_kind` | text | `client_credentials` \| `auth_code` \| `basic` \| `none` |
| `config` | jsonb | non-secret vendor bits: scope, audience, practice id |
| `secrets` | jsonb | **encrypted at rest**, never returned by any API |
| `active` | bool | |

> **Why JSONB instead of columns.** Every vendor needs a different 3 fields.
> 25 nullable columns means nobody knows which apply. A JSON schema per
> `auth_kind` validates it, and adding a vendor adds **no migration**.

### `api_key`
| Column | Type | Note |
|---|---|---|
| `id` | uuid PK | |
| `tenant_id` | uuid FK | ← **this is the tenant scope. It comes from here, never from a request body.** |
| `key_hash` | text | sha256. The plaintext is shown once at creation. |
| `name`, `active`, `last_used_at` | | |

### `job`
| Column | Type | Note |
|---|---|---|
| `id` | uuid PK | |
| `tenant_id`, `connection_id` | uuid FK | |
| `idem_key` | text | **UNIQUE (tenant_id, idem_key)** ← duplicate clinical writes become impossible |
| `op`, `status`, `attempt` | | queued/running/ok/failed/dead |
| `request`, `result`, `error` | jsonb | |

That's the whole schema. Anything else is cache, and cache lives in Redis.

---

## 5. The connector interface

```python
# core/ports.py
class Connector:
    ehr: str                      # "canvas"
    capabilities: set[str]        # {"patient.read", "allergy.create", ...}

    async def read_patient(self, ctx, pid) -> Patient: ...
    async def search_patients(self, ctx, q) -> list[Patient]: ...
    async def read_allergies(self, ctx, pid, window) -> list[Allergy]: ...
    async def create_allergy(self, ctx, pid, allergy) -> WriteResult: ...
    # ... every method optional. Not implemented = not in capabilities = 501.
```

**Adding an EHR, start to finish:**

```bash
mkdir app/connectors/elation
```
```python
# app/connectors/elation/__init__.py
from app.connectors.fhir import FhirConnector
from app.core.registry import register

@register
class Elation(FhirConnector):
    ehr = "elation"
    capabilities = {"patient.read", "allergy.read", "medication.read"}
```
Restart. Done. It appears in `/v1/capabilities`, it routes, it's rate-limited,
retried, breaker-protected, and traced — because all of that lives in `core/`.

**Removing an EHR:** `rm -rf app/connectors/elation`. Nothing else references it.

---

## 6. The hot path — count the queries

```
POST /v1/patients/{pid}/clinical-summary?include=allergies,medications
│
├─ 1. auth: sha256(key) → Redis  ............................. 0 queries (cached 300s)
│                                                              1 query on cold miss
├─ 2. config: bundle(tenant, connection) → Redis  ............ 0 queries (cached 300s)
├─ 3. token: Redis GET  ...................................... 0 queries
│      miss → SET NX single-flight lock → ONE vendor auth call
│             (100 concurrent requests = 1 refresh, not 100)
├─ 4. capability check: in-memory set  ....................... 0 queries
├─ 5. vendor calls: asyncio.gather, ONE pooled connection  ... 0 queries
│      allergies ─┐
│      meds      ─┼─ parallel, not serial. Wall time = slowest, not sum.
│      conditions─┘
├─ 6. map → canonical  ....................................... 0 queries
└─ 7. respond
                                          TOTAL: 0 queries, warm. 2, cold.
```

The database is not in the request path. That is the entire performance design.

---

## 7. Failure handling

| What breaks | What happens |
|---|---|
| One vendor slow | Per-vendor concurrency cap. Other vendors untouched. |
| One vendor down | Breaker opens after 5 failures/30s → fast 503 + `Retry-After`. |
| One section fails | `partial[]` in the response. The other sections still return. |
| Token rejected | One refresh, one retry, then `connection.auth_failed` + alert. |
| Vendor 429 | Honour `Retry-After`, backoff with jitter. |
| Redis down | Degrade: tokens from DB, caching off. Slower, still correct. |
| Postgres down | Warm cache keeps serving reads. Writes 503. |

Every request carries a **deadline**. Vendor calls get `remaining / pending`.
Nothing runs unbounded.

---

## 8. Build order (5% at a time, verified at each step)

| # | Step | Verified by |
|---|---|---|
| 1 | Skeleton + Docker + `/healthz` | `curl /healthz` → 200 |
| 2 | DB + 4 models + admin | admin loads, CRUD works |
| 3 | Registry + ports + demo connector | `/v1/capabilities` lists demo |
| 4 | Canonical + demo read routes | `/v1/patients/x` returns canonical |
| 5 | Auth + tenant scope | wrong key → 401, other tenant → 404 |
| 6 | HTTP core: pool, retry, breaker, deadline | fault-injection test |
| 7 | Token cache + single-flight | 100 concurrent → 1 refresh |
| 8 | FHIR base connector | fixtures → canonical |
| 9 | Canvas (real vendor) | live sandbox call |
| 10 | Jobs + idempotent writes | double-submit → one record |
| 11 | Observability: metrics, structured logs | `/metrics` |

Each step ends with a running container and green tests. Nothing is built on
something unverified.
