"""Database models. Every tenant-owned table carries org_id and is always queried through the request org."""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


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
