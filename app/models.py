"""The entire database schema. Five tables.

    organization ──< connection ──< member
         │              │             the EHR APPLICATION, then the practices on it
         ├────────< api_key           how a caller proves which org it is
         └────────< job               async writes, idempotent by construction

Every API call carries ONE identifier: `member_id` (a uuid). The member
knows its connection, the connection knows its credentials, and the connection
plus environment resolve the endpoints. Nothing else is ever passed in.

The connection/practice split is the important one. An EHR application
(client_id + client_secret, registered once with the vendor) serves MANY
practices; only the practice identifier differs per clinic. Collapsing them
into one row means re-pasting a client secret for every practice you onboard,
and holding one OAuth token per practice instead of one per application.

Anything not here is cache, and cache lives in Redis.
"""
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.crypto import EncryptedJSON
from app.core.db import Base


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Organization(Base):
    """A customer organisation. The unit of isolation for everything.

    Deliberately has NO environment: one organisation routinely runs a sandbox
    connector and a production connector side by side while it migrates. The
    environment belongs to the credentials, which live on the connector.
    """

    __tablename__ = "organization"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    connections: Mapped[list["Connection"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan", lazy="selectin"
    )

    def __str__(self) -> str:
        return self.name


class Connection(Base):
    """One EHR **application** for one tenant — not one clinic.

    This holds what you registered with the vendor: client_id, client_secret,
    scope. Created ONCE. Every practice on this EHR hangs off it and reuses
    both the credentials and the cached OAuth token.

    `ehr` is the connector key and must match a folder under app/connectors/.
    No aliases: 'canvas', never 'canvas'/'canvasmedical'/'Canvas'. Aliases are
    how dispatch bugs get in.
    """

    __tablename__ = "connection"
    __table_args__ = (
        # An organisation may hold MANY apps for the same EHR — a separate
        # athenahealth registration per business line is normal. What is never
        # allowed is the SAME credentials registered twice, which is a mistake
        # rather than a configuration.
        UniqueConstraint("organization_id", "ehr", "credential_fingerprint",
                         name="uq_connection_org_ehr_cred"),
        Index("ix_connection_org_active", "organization_id", "active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False
    )
    ehr: Mapped[str] = mapped_column(String(50), nullable=False)
    label: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    # sha256 of the client_id. Lets the database reject a duplicate app
    # registration without ever storing the credential in the clear.
    credential_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    app_type: Mapped[str] = mapped_column(String(20), default="system", nullable=False)
    # sandbox | production. A vendor application is registered in exactly ONE
    # environment and its credentials only authenticate there, so the choice
    # belongs here — not on the organisation above, and not on the members
    # below, which inherit it.
    env: Mapped[str] = mapped_column(String(20), default="sandbox", nullable=False)

    # URLs are NOT stored here. They are vendor facts, resolved from
    # core/constants.py by (ehr, app_type, env). These two columns exist only
    # as a deliberate per-tenant OVERRIDE — a customer on a private Athena
    # host, or a proxy in front of the vendor. Empty means "use constants",
    # which is the normal case.
    base_url_override: Mapped[str] = mapped_column(Text, default="", nullable=False)
    auth_url_override: Mapped[str] = mapped_column(Text, default="", nullable=False)
    auth_kind: Mapped[str] = mapped_column(String(30), default="client_credentials", nullable=False)

    # App-level, non-secret: scope override, api version, audience.
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # App-level credentials — ENCRYPTED. Never returned by any API.
    secrets: Mapped[dict] = mapped_column(EncryptedJSON, default=dict, nullable=False)

    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    organization: Mapped[Organization] = relationship(back_populates="connections")
    members: Mapped[list["Member"]] = relationship(
        back_populates="connection", cascade="all, delete-orphan", lazy="selectin"
    )

    def __str__(self) -> str:
        return self.label or self.ehr


class Member(Base):
    """A practice / clinic on a Connection. **The unit every API call names.**

    `member.id` is the uuid the caller passes on every request. From it the
    bridge derives the connection, the credentials, the endpoints and the
    vendor's own practice identifier — so a caller never sends any of those.

    Onboarding one means: pick the connector, give it a name, type the
    vendor's practice identifier. No credentials.

    `config` carries the vendor identifiers (athena practice_id, a department
    id, a site id). `secrets` is normally EMPTY and exists only for the
    minority of vendors that issue per-practice credentials — when set, it
    overlays the connection's.
    """

    __tablename__ = "member"
    __table_args__ = (
        Index("ix_member_connection_active", "connection_id", "active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connection.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)

    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    secrets: Mapped[dict] = mapped_column(EncryptedJSON, default=dict, nullable=False)

    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # ── health, written by the admin's Validate action ───────────────────
    # NULLABLE on purpose: three states, not two.
    #   None  -> never checked. Saying "unhealthy" would be a lie.
    #   True  -> a token was issued AND this member's practice was reachable.
    #   False -> the last check failed; `health_message` says why.
    is_healthy: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    health_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # A stale True is worse than no answer, so the timestamp travels with it.
    health_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    connection: Mapped[Connection] = relationship(back_populates="members")

    def __str__(self) -> str:
        return self.name


class ApiKey(Base):
    """A caller's credential. THE source of tenant identity.

    Tenant scope is read from this row and from nowhere else — never from a
    request body, path, or header. That is what makes cross-tenant access
    structurally impossible rather than merely unlikely.
    """

    __tablename__ = "api_key"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    # sha256 of the key. The plaintext is shown once, at creation, and never stored.
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped[Organization] = relationship()

    def __str__(self) -> str:
        return f"{self.name} (…{self.key_hash[-6:]})"


class Job(Base):
    """An async operation — every clinical write goes through one.

    UNIQUE (organization_id, idem_key) is the whole idempotency guarantee: a client
    that times out and retries gets the SAME job back instead of creating a
    second allergy in a live chart.
    """

    __tablename__ = "job"
    __table_args__ = (
        UniqueConstraint("organization_id", "idem_key", name="uq_job_org_idem"),
        Index("ix_job_org_created", "organization_id", "created_at"),
        Index("ix_job_pending", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False
    )
    # Recorded so any job can be traced back to the member it ran for.
    member_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("member.id", ondelete="SET NULL"), nullable=True
    )

    idem_key: Mapped[str] = mapped_column(String(200), nullable=False)
    op: Mapped[str] = mapped_column(String(80), nullable=False)      # "allergy.create"
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    request: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __str__(self) -> str:
        return f"{self.op} [{self.status}]"
