from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.auth import Ctx, require
from app.db import get_db
from app.models import Conversation, Evaluation
from app.routers.schemas import ORM

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


class ScoreOut(ORM):
    id: int
    criterion_key: str
    criterion_name: str
    weight: float
    ai_score: int
    ai_percent: float
    passed: bool
    human_score: int | None
    explanation: str
    excerpts: list
    citations: list


class FindingOut(ORM):
    id: int
    kind: str
    text: str
    message_index: int | None
    verdict: str | None
    policy_violation: bool
    category: str | None
    explanation: str | None
    citations: list
    human_decision: str | None
    human_note: str | None


class EvaluationOut(ORM):
    id: int
    execution_id: str
    conversation_id: int
    config_id: int | None
    prompt_version_id: int
    criteria_version_id: int
    provider: str
    model: str
    model_used: str | None
    purpose: str
    status: str
    overall_score: float | None
    passed: bool | None
    has_violation: bool | None
    injection_detected: bool
    evidence_status: str | None
    needs_review: bool
    review_status: str
    human_overall_score: float | None
    human_passed: bool | None
    error_code: str | None
    error_message: str | None
    latency_ms: int | None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    batch_id: str | None
    regression_run_id: int | None
    created_at: datetime
    completed_at: datetime | None
    conversation_subject: str | None = None
    channel: str | None = None
    agent_name: str | None = None
    prompt_label: str | None = None
    criteria_label: str | None = None


class EvaluationDetail(EvaluationOut):
    result: dict | None
    trace: list
    scores: list[ScoreOut]
    findings: list[FindingOut]


def scoped_evaluations(ctx: Ctx):
    q = select(Evaluation).join(Conversation, Conversation.id == Evaluation.conversation_id).where(Evaluation.org_id == ctx.org_id)
    if ctx.is_agent:  # agents only see evaluations of their own conversations
        q = q.where(Conversation.agent_id == ctx.user.id)
    return q


def to_out(ev: Evaluation, cls=EvaluationOut):
    return cls.model_validate(ev).model_copy(update={
        "conversation_subject": ev.conversation.subject, "channel": ev.conversation.channel,
        "agent_name": ev.conversation.agent_name,
        "prompt_label": f"{ev.prompt_version.name} v{ev.prompt_version.version}",
        "criteria_label": f"{ev.criteria_version.name} v{ev.criteria_version.version}",
    })


@router.get("")
def list_evaluations(
    purpose: str | None = "production", status: str | None = None, conversation_id: int | None = None,
    config_id: int | None = None, model: str | None = None, needs_review: bool | None = None,
    review_status: str | None = None, passed: bool | None = None, has_violation: bool | None = None,
    channel: str | None = None, batch_id: str | None = None,
    date_from: datetime | None = None, date_to: datetime | None = None,
    limit: int = Query(25, le=200), offset: int = 0,
    ctx: Ctx = Depends(require("evaluations.read")), db: Session = Depends(get_db),
):
    q = scoped_evaluations(ctx)
    filters = {
        Evaluation.purpose: None if purpose == "all" else purpose, Evaluation.status: status, Evaluation.conversation_id: conversation_id,
        Evaluation.config_id: config_id, Evaluation.model: model, Evaluation.needs_review: needs_review,
        Evaluation.review_status: review_status, Evaluation.passed: passed, Evaluation.has_violation: has_violation,
        Conversation.channel: channel, Evaluation.batch_id: batch_id,
    }
    for col, val in filters.items():
        if val is not None:
            q = q.where(col == val)
    if date_from:
        q = q.where(Evaluation.created_at >= date_from)
    if date_to:
        q = q.where(Evaluation.created_at <= date_to)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.options(selectinload(Evaluation.conversation), selectinload(Evaluation.prompt_version),
                                selectinload(Evaluation.criteria_version))
                      .order_by(Evaluation.created_at.desc(), Evaluation.id.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [to_out(r) for r in rows]}


@router.get("/{evaluation_id}", response_model=EvaluationDetail)
def get_evaluation(evaluation_id: int, ctx: Ctx = Depends(require("evaluations.read")), db: Session = Depends(get_db)):
    ev = db.scalar(scoped_evaluations(ctx).where(Evaluation.id == evaluation_id))
    if not ev:
        raise HTTPException(404, "Evaluation not found")
    return to_out(ev, EvaluationDetail)
