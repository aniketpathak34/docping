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

    # ── authorization_code apps (app_type provider | patient) ───────────
    # A `system` app never needs these: it authenticates as itself. A provider
    # or patient app authenticates AS A PERSON, which means a browser
    # redirect, so the URI has to be registered with the vendor and match
    # byte-for-byte on the way back.
    redirect_uri: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Where the CUSTOMER's app wants the user returned once we are done. Kept
    # apart from `redirect_uri` because the vendor only ever sees ours.
    org_redirect_uri: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # The vendor's own id for this registration, when they issue one that is
    # not the client_id (athena calls it a practice/app id).
    ehr_app_id: Mapped[str] = mapped_column(String(120), default="", nullable=False)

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

    # ── authorization, for provider/patient apps ─────────────────────────
    # Only the STATUS lives here. The authorize code, refresh token and PKCE
    # verifier are credentials, so they stay in the encrypted `secrets` column
    # rather than getting plaintext columns of their own — which is what the
    # Django service does, and the one thing from it worth not copying.
    is_authorized: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    authorized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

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


class SigningKey(Base):
    """An asymmetric keypair for SMART Backend Services assertions.

    Its own table, not a blob inside `connection.secrets`, because a key has a
    lifecycle the credentials around it do not: it is generated, published,
    rotated with an overlap, then retired. Rows make that history visible and
    let the JWKS endpoint read every active key with one query instead of
    decrypting every connection.

    The PRIVATE half is encrypted at rest. The public half is a plain JWK —
    it is published to the world by design, so encrypting it would only make
    the JWKS endpoint slower.
    """

    __tablename__ = "signing_key"
    __table_args__ = (
        UniqueConstraint("connection_id", "kid", name="uq_signing_key_conn_kid"),
        Index("ix_signing_key_active", "connection_id", "active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connection.id", ondelete="CASCADE"), nullable=False
    )
    # RFC 7638 thumbprint. Derived from the key, so a JWKS document and an
    # assertion header can never disagree about which key signed what.
    kid: Mapped[str] = mapped_column(String(64), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(10), default="RS384", nullable=False)
    private_key: Mapped[dict] = mapped_column(EncryptedJSON, default=dict, nullable=False)
    public_jwk: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    connection: Mapped[Connection] = relationship()

    def __str__(self) -> str:
        return f"{self.kid[:12]}… ({self.algorithm})"


class ApiLog(Base):
    """One row per API call. The answer to "what did that integration send us?".

    Deliberately NOT the application log: this is queryable history a support
    person can filter by member and status without shell access to stdout.

    Two rules keep it safe to keep:
      * `request_body` and `response_body` are capped — a 5MB FHIR bundle is
        not worth storing to find out a call 500'd.
      * nothing here is a credential. The API key is recorded as its
        organisation, never as the key itself.
    """

    __tablename__ = "api_log"
    __table_args__ = (
        Index("ix_api_log_org_created", "organization_id", "created_at"),
        Index("ix_api_log_member_created", "member_id", "created_at"),
        Index("ix_api_log_status", "status_code", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    request_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id", ondelete="SET NULL"), nullable=True
    )
    member_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("member.id", ondelete="SET NULL"), nullable=True
    )

    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    ehr: Mapped[str] = mapped_column(String(50), default="", nullable=False)

    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    request_body: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    response_body: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_type: Mapped[str | None] = mapped_column(String(80), nullable=True)

    # ── the upstream side of the call ───────────────────────────────────
    # What we asked the EHR and what it said back. When a caller reports a
    # failure this is almost always the answer, and without it the only
    # record is our own status code — which says a call failed, not why.
    vendor_calls: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    vendor_status: Mapped[int | None] = mapped_column(Integer, nullable=True)

    client_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    def __str__(self) -> str:
        return f"{self.method} {self.path} -> {self.status_code}"


class Webhook(Base):
    """Where to notify an organisation when something happens on its data.

    An outbound counterpart to `api_key`: that is how a caller reaches us,
    this is how we reach them. Scoped to the organisation, not the connector,
    because a customer wants one endpoint for everything rather than one per
    EHR they happen to be on.

    `secret` signs the payload (HMAC), so a receiver can prove a delivery came
    from us and not from anyone who learned the URL. Encrypted at rest, like
    every other credential.
    """

    __tablename__ = "webhook"
    __table_args__ = (
        Index("ix_webhook_org_active", "organization_id", "active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    # Which events to send. Empty means everything — a filter nobody set
    # should not silently deliver nothing.
    events: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    secrets: Mapped[dict] = mapped_column(EncryptedJSON, default=dict, nullable=False)

    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # A URL nobody has proven they control is not delivered to. Stops a typo
    # from posting one organisation's events at another's server.
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    last_delivery_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    organization: Mapped[Organization] = relationship()

    def __str__(self) -> str:
        return self.name or self.url


class AdminUser(Base):
    """A person who can sign in to the admin.

    Replaces the single ADMIN_USER/ADMIN_PASSWORD pair from the environment.
    One shared login cannot answer "who changed this connector", and in a
    system holding vendor credentials for patient data that is a question that
    gets asked eventually.

    Passwords are stored as a salted hash, never encrypted — encryption is
    reversible and nothing here ever needs the original back.
    """

    __tablename__ = "admin_user"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    # NULL = platform staff, who see every organisation. Set = scoped to one.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(20), default="member", nullable=False)

    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    organization: Mapped[Organization | None] = relationship()

    @property
    def is_staff(self) -> bool:
        """Platform staff, not scoped to one customer."""
        return self.organization_id is None

    def __str__(self) -> str:
        return self.email
