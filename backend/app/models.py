"""Database models. Every tenant-owned table carries org_id and is always queried through the request org."""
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
