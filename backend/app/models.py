"""Database models. Every tenant-owned table carries org_id and is always queried through the request org."""
import uuid
from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Boolean, Computed, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

EMBEDDING_DIM = 384  # BAAI/bge-small-en-v1.5


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role:
    SUPER_ADMIN = "super_admin"
    ORG_ADMIN = "org_admin"
    QUALITY_MANAGER = "quality_manager"
    REVIEWER = "reviewer"
    SUPPORT_AGENT = "support_agent"
    ALL = (SUPER_ADMIN, ORG_ADMIN, QUALITY_MANAGER, REVIEWER, SUPPORT_AGENT)


DEFAULT_ORG_SETTINGS = {
    # quality gate used by regression runs before a model config can be promoted
    "gate": {
        "min_violation_recall": 0.85,
        "min_violation_precision": 0.75,
        "min_accuracy": 0.80,
        "max_score_mae": 12.0,
        "max_failure_rate": 0.10,
        "max_recall_drop_vs_baseline": 0.05,
    },
    # share of passing evaluations that still get sent to human review
    "review_sample_rate": 0.10,
}


class OrgScoped:
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    industry: Mapped[str | None] = mapped_column(String(80))
    settings: Mapped[dict] = mapped_column(JSON, default=lambda: dict(DEFAULT_ORG_SETTINGS))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    # null only for super admins, who are not members of a tenant
    org_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(30))
    password_hash: Mapped[str] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    org: Mapped[Organization | None] = relationship()


class Channel:
    PHONE = "phone"
    EMAIL = "email"
    CHAT = "chat"
    ALL = (PHONE, EMAIL, CHAT)


class Conversation(OrgScoped, Base):
    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("org_id", "content_hash", name="uq_conversation_content"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str | None] = mapped_column(String(80))
    channel: Mapped[str] = mapped_column(String(10), index=True)
    subject: Mapped[str | None] = mapped_column(String(300))
    customer_name: Mapped[str | None] = mapped_column(String(120))
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    agent_name: Mapped[str | None] = mapped_column(String(120))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    source_format: Mapped[str] = mapped_column(String(10))
    # reference conversations belong to evaluation datasets and are kept out of production stats
    is_reference: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    messages: Mapped[list["Message"]] = relationship(order_by="Message.seq", cascade="all, delete-orphan")
    agent: Mapped[User | None] = relationship()


class Message(OrgScoped, Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    speaker_role: Mapped[str] = mapped_column(String(10))  # agent | customer | system
    speaker_name: Mapped[str | None] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KbDocument(OrgScoped, Base):
    __tablename__ = "kb_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    doc_type: Mapped[str] = mapped_column(String(20))  # policy | faq | product | refund
    filename: Mapped[str | None] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    # only active documents count as authorized evidence
    status: Mapped[str] = mapped_column(String(12), default="active")
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    chunks: Mapped[list["KbChunk"]] = relationship(order_by="KbChunk.chunk_index", cascade="all, delete-orphan", back_populates="document")


class KbChunk(OrgScoped, Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        Index("ix_kb_chunks_tsv", "tsv", postgresql_using="gin"),
        Index("ix_kb_chunks_embedding", "embedding", postgresql_using="hnsw",
              postgresql_ops={"embedding": "vector_cosine_ops"}),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("kb_documents.id", ondelete="CASCADE"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    embedding = mapped_column(Vector(EMBEDDING_DIM))
    tsv = mapped_column(TSVECTOR, Computed("to_tsvector('english', coalesce(section, '') || ' ' || text)", persisted=True))

    document: Mapped[KbDocument] = relationship(back_populates="chunks")


class VersionStatus:
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class CriteriaVersion(OrgScoped, Base):
    """A named, versioned set of evaluation criteria. Published versions are immutable,
    so every historical evaluation can point at exactly the rules it was scored with."""
    __tablename__ = "criteria_versions"
    __table_args__ = (UniqueConstraint("org_id", "name", "version", name="uq_criteria_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    # [{key, name, description, weight, pass_threshold (0-100), mandatory}]
    criteria: Mapped[list] = mapped_column(JSON)
    overall_pass_threshold: Mapped[float] = mapped_column(default=70.0)
    status: Mapped[str] = mapped_column(String(12), default=VersionStatus.DRAFT)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PromptVersion(OrgScoped, Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("org_id", "name", "version", name="uq_prompt_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer)
    system_prompt: Mapped[str] = mapped_column(Text)
    user_template: Mapped[str] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default=VersionStatus.DRAFT)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EvalConfig(OrgScoped, Base):
    """Model configuration = provider + model + prompt version + criteria version.
    Exactly one per org is 'production'; new ones start as 'candidate' and must pass regression."""
    __tablename__ = "eval_configs"
    __table_args__ = (
        Index("uq_one_production_config", "org_id", unique=True, postgresql_where=text("status = 'production'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    provider: Mapped[str] = mapped_column(String(20))  # anthropic | mock
    model: Mapped[str] = mapped_column(String(60))
    fallback_model: Mapped[str | None] = mapped_column(String(60))
    effort: Mapped[str | None] = mapped_column(String(10))
    prompt_version_id: Mapped[int] = mapped_column(ForeignKey("prompt_versions.id"))
    criteria_version_id: Mapped[int] = mapped_column(ForeignKey("criteria_versions.id"))
    status: Mapped[str] = mapped_column(String(12), default="candidate")  # candidate | production | retired
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    prompt_version: Mapped[PromptVersion] = relationship()
    criteria_version: Mapped[CriteriaVersion] = relationship()


class Evaluation(OrgScoped, Base):
    """One AI evaluation execution. Stores the exact prompt/criteria version and model used,
    the validated AI output, the deterministic score, and observability data (tokens, cost, stages)."""
    __tablename__ = "evaluations"
    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[str] = mapped_column(String(36), unique=True, default=lambda: str(uuid.uuid4()))
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    config_id: Mapped[int | None] = mapped_column(ForeignKey("eval_configs.id", ondelete="SET NULL"), index=True)
    prompt_version_id: Mapped[int] = mapped_column(ForeignKey("prompt_versions.id"))
    criteria_version_id: Mapped[int] = mapped_column(ForeignKey("criteria_versions.id"))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(60))
    model_used: Mapped[str | None] = mapped_column(String(60))  # differs from model when fallback kicked in
    # production evaluations feed dashboards; playground / regression runs never do
    purpose: Mapped[str] = mapped_column(String(12), default="production", index=True)
    status: Mapped[str] = mapped_column(String(12), default="queued", index=True)
    overall_score: Mapped[float | None]
    passed: Mapped[bool | None]
    has_violation: Mapped[bool | None]
    injection_detected: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_status: Mapped[str | None] = mapped_column(String(12))  # sufficient | weak | none
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    review_status: Mapped[str] = mapped_column(String(12), default="none")  # none | pending | approved | rejected
    human_overall_score: Mapped[float | None]
    human_passed: Mapped[bool | None]
    result: Mapped[dict | None] = mapped_column(JSON)
    trace: Mapped[list] = mapped_column(JSON, default=list)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None]
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(default=0.0)
    batch_id: Mapped[str | None] = mapped_column(String(36), index=True)
    regression_run_id: Mapped[int | None] = mapped_column(Integer, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    conversation: Mapped[Conversation] = relationship()
    config: Mapped[EvalConfig | None] = relationship()
    prompt_version: Mapped[PromptVersion] = relationship()
    criteria_version: Mapped[CriteriaVersion] = relationship()
    scores: Mapped[list["EvaluationScore"]] = relationship(cascade="all, delete-orphan", order_by="EvaluationScore.id")
    findings: Mapped[list["Finding"]] = relationship(cascade="all, delete-orphan", order_by="Finding.id")


class EvaluationScore(OrgScoped, Base):
    """Per-criterion score. ai_score is what the model said (1-5); human_score is the reviewer's correction."""
    __tablename__ = "evaluation_scores"
    id: Mapped[int] = mapped_column(primary_key=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), index=True)
    criterion_key: Mapped[str] = mapped_column(String(60), index=True)
    criterion_name: Mapped[str] = mapped_column(String(120))
    weight: Mapped[float]
    ai_score: Mapped[int]
    ai_percent: Mapped[float]
    passed: Mapped[bool]
    human_score: Mapped[int | None]
    explanation: Mapped[str] = mapped_column(Text)
    excerpts: Mapped[list] = mapped_column(JSON, default=list)
    citations: Mapped[list] = mapped_column(JSON, default=list)


class Finding(OrgScoped, Base):
    """Something the evaluation found: a verified/contradicted claim, a policy violation,
    a prompt-injection attempt, or an output validation problem. Reviewers approve or reject each."""
    __tablename__ = "findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # claim | injection | validation
    text: Mapped[str] = mapped_column(Text)
    message_index: Mapped[int | None]
    verdict: Mapped[str | None] = mapped_column(String(24))
    policy_violation: Mapped[bool] = mapped_column(Boolean, default=False)
    category: Mapped[str | None] = mapped_column(String(40), index=True)
    explanation: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    human_decision: Mapped[str | None] = mapped_column(String(10))  # approved | rejected
    human_note: Mapped[str | None] = mapped_column(Text)


class Job(OrgScoped, Base):
    """Background work item, consumed by app.worker with SELECT ... FOR UPDATE SKIP LOCKED.

    Duplicate prevention: a partial unique index allows only one *active* (queued/running) job per
    idempotency key, e.g. "eval:<conversation>:<config>", so double clicks or overlapping batches
    cannot evaluate the same conversation twice at once.
    """
    __tablename__ = "jobs"
    __table_args__ = (
        Index("uq_active_job_key", "org_id", "idempotency_key", unique=True,
              postgresql_where=text("status IN ('queued', 'running')")),
        Index("ix_jobs_claim", "status", "run_after"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # evaluate | regression
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | succeeded | failed | cancelled
    priority: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    idempotency_key: Mapped[str] = mapped_column(String(120))
    batch_id: Mapped[str | None] = mapped_column(String(36), index=True)
    evaluation_id: Mapped[int | None] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), index=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    locked_by: Mapped[str | None] = mapped_column(String(80))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Review(OrgScoped, Base):
    """A reviewer's verdict on an evaluation. The AI result is never overwritten: human scores live
    next to AI scores (EvaluationScore.human_score, Finding.human_decision) and this row keeps history."""
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), index=True)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decision: Mapped[str] = mapped_column(String(10))  # approved | rejected
    feedback: Mapped[str | None] = mapped_column(Text)
    score_changes: Mapped[dict] = mapped_column(JSON, default=dict)  # {criterion: [ai, human]}
    finding_changes: Mapped[dict] = mapped_column(JSON, default=dict)  # {finding_id: decision}
    human_overall_score: Mapped[float | None]
    human_passed: Mapped[bool | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    reviewer: Mapped[User | None] = relationship()


class Dataset(OrgScoped, Base):
    """Reference dataset: conversations with the answer we expect. Kept apart from production data;
    its conversations are marked is_reference and its evaluations use purpose='regression'."""
    __tablename__ = "datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    items: Mapped[list["DatasetItem"]] = relationship(cascade="all, delete-orphan", order_by="DatasetItem.id")


class DatasetItem(OrgScoped, Base):
    __tablename__ = "dataset_items"
    __table_args__ = (UniqueConstraint("dataset_id", "conversation_id", name="uq_dataset_conversation"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    label: Mapped[str | None] = mapped_column(String(40))  # scenario type, e.g. policy_violation
    expected_compliant: Mapped[bool] = mapped_column(Boolean)
    expected_score: Mapped[float | None]
    expected_violations: Mapped[list] = mapped_column(JSON, default=list)  # categories, e.g. ["refund"]
    expected_evidence: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    conversation: Mapped[Conversation] = relationship()


class RegressionRun(OrgScoped, Base):
    __tablename__ = "regression_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    candidate_config_id: Mapped[int] = mapped_column(ForeignKey("eval_configs.id", ondelete="CASCADE"), index=True)
    baseline_config_id: Mapped[int | None] = mapped_column(ForeignKey("eval_configs.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | completed | failed
    auto_promote: Mapped[bool] = mapped_column(Boolean, default=False)
    triggered_by: Mapped[str] = mapped_column(String(12), default="manual")  # manual | schedule
    thresholds: Mapped[dict] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict | None] = mapped_column(JSON)  # {"candidate": {...}, "baseline": {...}}
    gate: Mapped[dict | None] = mapped_column(JSON)  # {"passed": bool, "checks": [...]}
    promoted: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    dataset: Mapped[Dataset] = relationship()
    candidate: Mapped[EvalConfig] = relationship(foreign_keys=[candidate_config_id])
    baseline: Mapped[EvalConfig | None] = relationship(foreign_keys=[baseline_config_id])


class Alert(OrgScoped, Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))  # regression_gate_failed | ...
    severity: Mapped[str] = mapped_column(String(10), default="warning")
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
