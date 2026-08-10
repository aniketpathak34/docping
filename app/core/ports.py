"""The connector interface.

Every method is optional. The base raises `NotSupported`; a connector that
overrides a method supports that operation, and one that doesn't, doesn't.

The important consequence: **capabilities are computed, never declared.**

    Connector.capabilities()   ->  {"patient.read", "allergy.read", ...}

There is no hand-maintained capability list to drift out of sync with the code,
because the code IS the list. A connector cannot claim something it hasn't
implemented, and cannot silently implement something the matrix doesn't show.
"""
from typing import Any

from app.core.canonical import (
    Allergy,
    Appointment,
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
from app.errors import NotSupported


class ConnCtx:
    """Everything a connector needs to talk to ONE member's EHR.

    Built per request from cached config — no database access, no ORM objects.
    A connector receives plain data and can be tested with a dict.
    """

    __slots__ = ("org_id", "org_name", "member_id", "member_name",
                 "connection_id", "connection_label", "ehr", "app_type", "env",
                 "practice_id", "has_member_secrets",
                 "base_url", "auth_url", "auth_kind", "config", "secrets")

    def __init__(self, *, org_id: str = "", org_name: str = "",
                 member_id: str = "", member_name: str = "",
                 connection_id: str = "", connection_label: str = "",
                 ehr: str = "", app_type: str = "system", env: str = "sandbox",
                 practice_id: str = "",
                 base_url: str = "", auth_url: str = "", auth_kind: str = "none",
                 config: dict[str, Any] | None = None,
                 secrets: dict[str, Any] | None = None,
                 has_member_secrets: bool = False) -> None:
        # ── the full identity chain, so any call can be traced end to end ──
        self.org_id = org_id
        self.org_name = org_name
        self.member_id = member_id              # the uuid the caller passed
        self.member_name = member_name
        self.connection_id = connection_id      # the EHR app it resolved to
        self.connection_label = connection_label
        self.ehr = ehr
        self.app_type = app_type
        self.env = env
        # The VENDOR's own practice identifier (athena practiceid).
        self.practice_id = practice_id
        self.base_url = base_url.rstrip("/")
        self.auth_url = auth_url
        self.auth_kind = auth_kind
        self.config = config or {}
        self.secrets = secrets or {}
        # True only when this member carries its OWN credentials. Decides
        # whether the OAuth token can be shared across members.
        self.has_member_secrets = has_member_secrets

    def trace(self) -> dict[str, str]:
        """The identity chain, for response meta and log lines.

        This is how you answer "which member was this call for?" — the ids
        travel with every response and every log line, never the PHI.
        """
        return {
            "organization": self.org_name,
            "organization_id": self.org_id,
            "member_id": self.member_id,
            "member": self.member_name,
            "connection_id": self.connection_id,
            "ehr": self.ehr,
            "env": self.env,
        }


class Connector:
    """Base class. Subclass it, override what the vendor supports, register it."""

    ehr: str = ""            # must match the folder name and Connection.ehr
    display_name: str = ""

    # ── patient ──────────────────────────────────────────────────────────
    async def read_patient(self, ctx: ConnCtx, patient_id: str) -> Patient:
        raise NotSupported(f"{self.ehr}: patient.read")

    async def search_patients(self, ctx: ConnCtx, query: PatientQuery) -> Page[Patient]:
        raise NotSupported(f"{self.ehr}: patient.search")

    async def create_patient(self, ctx: ConnCtx, patient: Patient) -> WriteResult:
        raise NotSupported(f"{self.ehr}: patient.create")

    async def update_patient(self, ctx: ConnCtx, patient_id: str, patient: Patient) -> WriteResult:
        raise NotSupported(f"{self.ehr}: patient.update")

    # ── clinical reads ───────────────────────────────────────────────────
    async def read_allergies(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Allergy]:
        raise NotSupported(f"{self.ehr}: allergy.read")

    async def read_medications(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Medication]:
        raise NotSupported(f"{self.ehr}: medication.read")

    async def read_conditions(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Condition]:
        raise NotSupported(f"{self.ehr}: condition.read")

    async def read_vitals(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Vital]:
        raise NotSupported(f"{self.ehr}: vital.read")

    async def read_encounters(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Encounter]:
        raise NotSupported(f"{self.ehr}: encounter.read")

    async def read_coverages(self, ctx: ConnCtx, patient_id: str, window: Window) -> Page[Coverage]:
        raise NotSupported(f"{self.ehr}: coverage.read")

    # ── clinical writes ──────────────────────────────────────────────────
    async def create_allergy(self, ctx: ConnCtx, patient_id: str, allergy: Allergy) -> WriteResult:
        raise NotSupported(f"{self.ehr}: allergy.create")

    async def create_condition(self, ctx: ConnCtx, patient_id: str, condition: Condition) -> WriteResult:
        raise NotSupported(f"{self.ehr}: condition.create")

    async def create_vital(self, ctx: ConnCtx, patient_id: str, vital: Vital) -> WriteResult:
        raise NotSupported(f"{self.ehr}: vital.create")

    # ── scheduling / directory ───────────────────────────────────────────
    async def read_appointments(self, ctx: ConnCtx, window: Window,
                                patient_id: str | None = None) -> Page[Appointment]:
        raise NotSupported(f"{self.ehr}: appointment.read")

    async def create_appointment(self, ctx: ConnCtx, appointment: Appointment) -> WriteResult:
        raise NotSupported(f"{self.ehr}: appointment.create")

    async def read_providers(self, ctx: ConnCtx) -> Page[Provider]:
        raise NotSupported(f"{self.ehr}: provider.read")

    # ── health ───────────────────────────────────────────────────────────
    async def check(self, ctx: ConnCtx) -> bool:
        """Prove the CONNECTOR's credentials actually authenticate.

        Used by the admin's validate button so bad credentials surface at setup
        time rather than during a patient lookup."""
        return True

    async def check_member(self, ctx: ConnCtx) -> bool:
        """Prove this MEMBER's own configuration works — typically that its
        practice identifier is one the credentials are authorised for.

        Credentials can be perfect while a practice id is wrong, and that is a
        different fix, so it is a separate check. Default: nothing to verify."""
        return True


# Method name -> capability string. The single mapping table in the system.
OPERATIONS: dict[str, str] = {
    "read_patient": "patient.read",
    "search_patients": "patient.search",
    "create_patient": "patient.create",
    "update_patient": "patient.update",
    "read_allergies": "allergy.read",
    "read_medications": "medication.read",
    "read_conditions": "condition.read",
    "read_vitals": "vital.read",
    "read_encounters": "encounter.read",
    "read_coverages": "coverage.read",
    "create_allergy": "allergy.create",
    "create_condition": "condition.create",
    "create_vital": "vital.create",
    "read_appointments": "appointment.read",
    "create_appointment": "appointment.create",
    "read_providers": "provider.read",
}

# Clinical-summary sections -> the method that fills them.
SUMMARY_SECTIONS: dict[str, str] = {
    "allergies": "read_allergies",
    "medications": "read_medications",
    "conditions": "read_conditions",
    "vitals": "read_vitals",
    "encounters": "read_encounters",
    "coverages": "read_coverages",
}


def capabilities_of(cls: type[Connector]) -> set[str]:
    """Derive capabilities by comparing methods against the base class.

    Overridden == implemented == supported. This cannot drift, because there is
    nothing separate to keep in sync.
    """
    return {
        cap
        for method, cap in OPERATIONS.items()
        if getattr(cls, method, None) is not getattr(Connector, method, None)
    }
