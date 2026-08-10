"""Demo EHR — a real connector that needs no credentials and no network.

Why this exists:
  * the full request path can be exercised before any vendor is configured
  * tests are hermetic and fast — no sandbox, no secrets, no flakiness
  * it is the reference example for writing a new connector

Data is deterministic: the same patient id always yields the same record, so
tests can assert exact values.
"""
import hashlib
from datetime import date, timedelta

from app.core.canonical import (
    Allergy,
    Appointment,
    Coding,
    Condition,
    Coverage,
    Encounter,
    Medication,
    Page,
    Patient,
    PatientQuery,
    Provider,
    Vital,
    Window,
    WriteResult,
)
from app.core.ports import ConnCtx, Connector
from app.core.registry import register

_FIRST = ["Ada", "Grace", "Alan", "Linus", "Barbara", "Ken", "Margaret", "Edsger"]
_LAST = ["Lovelace", "Hopper", "Turing", "Torvalds", "Liskov", "Thompson", "Hamilton"]


def _seed(patient_id: str) -> int:
    return int(hashlib.sha256(patient_id.encode()).hexdigest()[:8], 16)


def _iso(days_ago: int) -> str:
    return (date(2026, 1, 1) - timedelta(days=days_ago)).isoformat()


@register
class DemoConnector(Connector):
    ehr = "demo"
    display_name = "Demo EHR (no credentials)"

    # ── patient ──────────────────────────────────────────────────────────
    async def read_patient(self, ctx: ConnCtx, patient_id: str) -> Patient:
        n = _seed(patient_id)
        return Patient(
            id=patient_id,
            mrn=f"MRN{n % 100000:05d}",
            first_name=_FIRST[n % len(_FIRST)],
            last_name=_LAST[(n // 7) % len(_LAST)],
            dob=_iso(9000 + n % 8000),
            gender=["female", "male", "other"][n % 3],
            phone=f"+1555{n % 10000000:07d}",
            email=f"patient{n % 1000}@example.test",
            address_line=f"{n % 9999} Example St",
            city="Springfield", state="IL", postal_code=f"{60000 + n % 999}",
            active=True,
        )

    async def search_patients(self, ctx: ConnCtx, query: PatientQuery) -> Page[Patient]:
        base = query.mrn or query.last_name or query.first_name or "demo"
        items = [await self.read_patient(ctx, f"{base}-{i}") for i in range(min(query.limit, 3))]
        return Page[Patient](items=items, total=len(items))

    async def create_patient(self, ctx: ConnCtx, patient: Patient) -> WriteResult:
        key = f"{patient.first_name}{patient.last_name}{patient.dob}"
        return WriteResult(id=f"demo-{_seed(key) % 1000000}", created=True)

    # ── clinical reads ───────────────────────────────────────────────────
    async def read_allergies(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Allergy]:
        n = _seed(patient_id)
        rows = [
            Allergy(id=f"{patient_id}-al-1", substance="Penicillin",
                    code=Coding(code="7980", system="RxNorm", display="Penicillin G"),
                    reaction="Hives", severity="moderate", status="active",
                    onset=_iso(400 + n % 900), recorded=_iso(300)),
            Allergy(id=f"{patient_id}-al-2", substance="Peanut",
                    code=Coding(code="256349002", system="SNOMED", display="Peanut"),
                    reaction="Anaphylaxis", severity="severe", status="active",
                    onset=_iso(2000), recorded=_iso(1800)),
        ]
        return Page[Allergy](items=[r for r in rows if window.contains(r.onset)])

    async def read_medications(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Medication]:
        rows = [
            Medication(id=f"{patient_id}-md-1", name="Lisinopril",
                       code=Coding(code="29046", system="RxNorm", display="Lisinopril"),
                       dose="10", unit="mg", route="oral", frequency="once daily",
                       status="active", start=_iso(200), prescriber="Dr. Chen"),
            Medication(id=f"{patient_id}-md-2", name="Metformin",
                       code=Coding(code="6809", system="RxNorm", display="Metformin"),
                       dose="500", unit="mg", route="oral", frequency="twice daily",
                       status="active", start=_iso(600), prescriber="Dr. Chen"),
        ]
        return Page[Medication](items=[r for r in rows if window.contains(r.start)])

    async def read_conditions(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Condition]:
        rows = [
            Condition(id=f"{patient_id}-cd-1", name="Essential hypertension",
                      code=Coding(code="I10", system="ICD10", display="Essential hypertension"),
                      category="problem-list", status="active", onset=_iso(700), recorded=_iso(690)),
            Condition(id=f"{patient_id}-cd-2", name="Type 2 diabetes mellitus",
                      code=Coding(code="E11.9", system="ICD10", display="Type 2 diabetes"),
                      category="problem-list", status="active", onset=_iso(1100), recorded=_iso(1090)),
        ]
        return Page[Condition](items=[r for r in rows if window.contains(r.onset)])

    async def read_vitals(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Vital]:
        n = _seed(patient_id)
        rows = [
            Vital(id=f"{patient_id}-vt-1", name="Systolic blood pressure",
                  code=Coding(code="8480-6", system="LOINC"),
                  value=str(110 + n % 40), unit="mmHg", taken_at=_iso(10)),
            Vital(id=f"{patient_id}-vt-2", name="Heart rate",
                  code=Coding(code="8867-4", system="LOINC"),
                  value=str(60 + n % 40), unit="bpm", taken_at=_iso(10)),
            Vital(id=f"{patient_id}-vt-3", name="Body weight",
                  code=Coding(code="29463-7", system="LOINC"),
                  value=str(60 + n % 50), unit="kg", taken_at=_iso(45)),
        ]
        return Page[Vital](items=[r for r in rows if window.contains(r.taken_at)])

    async def read_encounters(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Encounter]:
        rows = [
            Encounter(id=f"{patient_id}-en-1", type="ambulatory", status="finished",
                      start=_iso(10), end=_iso(10), provider="Dr. Chen",
                      location="Main Clinic", reason="Routine follow-up"),
        ]
        return Page[Encounter](items=[r for r in rows if window.contains(r.start)])

    async def read_coverages(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Coverage]:
        n = _seed(patient_id)
        return Page[Coverage](items=[
            Coverage(id=f"{patient_id}-cv-1", payer="Aetna", plan="PPO Select",
                     member_id=f"W{n % 1000000:06d}", group="GRP-4471",
                     status="active", start=_iso(365)),
        ])

    # ── writes ───────────────────────────────────────────────────────────
    async def create_allergy(self, ctx: ConnCtx, patient_id: str, allergy: Allergy) -> WriteResult:
        return WriteResult(id=f"{patient_id}-al-{_seed(allergy.substance or 'x') % 10000}", created=True)

    async def create_vital(self, ctx: ConnCtx, patient_id: str, vital: Vital) -> WriteResult:
        return WriteResult(id=f"{patient_id}-vt-{_seed(vital.name or 'x') % 10000}", created=True)

    # ── scheduling ───────────────────────────────────────────────────────
    async def read_appointments(self, ctx: ConnCtx, window: Window,
                                patient_id: str | None = None) -> Page[Appointment]:
        pid = patient_id or "demo-patient"
        rows = [
            Appointment(id=f"{pid}-ap-1", start=f"{_iso(-7)}T09:00:00Z",
                        end=f"{_iso(-7)}T09:30:00Z", status="booked",
                        type="follow-up", patient_id=pid, provider_id="prov-1",
                        location="Main Clinic"),
        ]
        return Page[Appointment](items=[r for r in rows if window.contains(r.start)])

    async def read_providers(self, ctx: ConnCtx) -> Page[Provider]:
        return Page[Provider](items=[
            Provider(id="prov-1", first_name="Wei", last_name="Chen",
                     specialty="Internal Medicine", npi="1234567893", active=True),
            Provider(id="prov-2", first_name="Rosa", last_name="Ortiz",
                     specialty="Family Medicine", npi="1987654321", active=True),
        ])
