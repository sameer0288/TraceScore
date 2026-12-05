"""Human review of AI evaluations.

Reviewers can correct individual criterion scores, approve or reject each AI finding and give
feedback. The human result is computed with the same deterministic scoring code as the AI one,
so "AI 62 / human 85" is an apples-to-apples comparison used for the AI accuracy metrics.
"""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.auth import Ctx, require
from app.db import get_db
from app.models import Evaluation, Review
from app.routers.evaluations import scoped_evaluations, to_out
from app.routers.schemas import ORM
from app.services.scoring import compute_score

router = APIRouter(tags=["reviews"])


class FindingDecision(BaseModel):
    id: int
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


class ReviewIn(BaseModel):
    decision: Literal["approved", "rejected"]
    feedback: str | None = Field(default=None, max_length=4000)
    scores: dict[str, int] = {}  # criterion_key -> corrected 1-5 score
    findings: list[FindingDecision] = []


class ReviewOut(ORM):
    id: int
    evaluation_id: int
    reviewer_id: int | None
    decision: str
    feedback: str | None
    score_changes: dict
    finding_changes: dict
    human_overall_score: float | None
    human_passed: bool | None
    created_at: datetime
    reviewer_name: str | None = None


@router.get("/reviews/queue")
def review_queue(limit: int = Query(50, le=200), offset: int = 0,
                 ctx: Ctx = Depends(require("reviews.write")), db: Session = Depends(get_db)):
    q = scoped_evaluations(ctx).where(Evaluation.purpose == "production", Evaluation.status == "completed",
                                      Evaluation.review_status == "pending")
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    # riskiest first: violations, then injections, then lowest scores
    rows = db.scalars(q.order_by(case((Evaluation.has_violation, 0), else_=1), case((Evaluation.injection_detected, 0), else_=1),
                                 Evaluation.overall_score.asc().nulls_last(), Evaluation.id).limit(limit).offset(offset)).all()
    return {"total": total, "items": [to_out(r) for r in rows]}


@router.post("/evaluations/{evaluation_id}/review", response_model=ReviewOut, status_code=201)
def submit_review(evaluation_id: int, body: ReviewIn, ctx: Ctx = Depends(require("reviews.write")),
                  db: Session = Depends(get_db)):
    ev = db.scalar(scoped_evaluations(ctx).where(Evaluation.id == evaluation_id))
    if not ev:
        raise HTTPException(404, "Evaluation not found")
    if ev.status != "completed" or ev.purpose != "production":
        raise HTTPException(409, "Only completed production evaluations can be reviewed")

    by_key = {s.criterion_key: s for s in ev.scores}
    unknown = set(body.scores) - set(by_key)
    if unknown:
        raise HTTPException(422, f"Unknown criteria: {sorted(unknown)}")
    if any(not 1 <= v <= 5 for v in body.scores.values()):
        raise HTTPException(422, "Scores must be between 1 and 5")
    findings = {f.id: f for f in ev.findings}
    if bad := [d.id for d in body.findings if d.id not in findings]:
        raise HTTPException(422, f"Findings {bad} do not belong to this evaluation")

    score_changes = {}
    for key, value in body.scores.items():
        s = by_key[key]
        s.human_score = value
        if value != s.ai_score:
            score_changes[key] = [s.ai_score, value]
    finding_changes = {}
    for d in body.findings:
        f = findings[d.id]
        f.human_decision, f.human_note = d.decision, d.note
        finding_changes[str(d.id)] = d.decision

    # human verdict: corrected scores (AI score where untouched) + violations the reviewer did not reject
    human_scores = {k: (s.human_score or s.ai_score) for k, s in by_key.items()}
    violation = any(f.policy_violation and f.human_decision != "rejected" for f in ev.findings if f.kind == "claim")
    sr = compute_score(ev.criteria_version.criteria, human_scores, ev.criteria_version.overall_pass_threshold, violation)

    ev.human_overall_score, ev.human_passed, ev.review_status, ev.needs_review = sr.overall, sr.passed, body.decision, False
    review = Review(org_id=ctx.org_id, evaluation_id=ev.id, reviewer_id=ctx.user.id, decision=body.decision,
                    feedback=body.feedback, score_changes=score_changes, finding_changes=finding_changes,
                    human_overall_score=sr.overall, human_passed=sr.passed)
    db.add(review)
    db.commit()
    return ReviewOut.model_validate(review).model_copy(update={"reviewer_name": ctx.user.name})


@router.get("/evaluations/{evaluation_id}/reviews", response_model=list[ReviewOut])
def review_history(evaluation_id: int, ctx: Ctx = Depends(require("evaluations.read")), db: Session = Depends(get_db)):
    if not db.scalar(scoped_evaluations(ctx).where(Evaluation.id == evaluation_id)):
        raise HTTPException(404, "Evaluation not found")
    rows = db.scalars(select(Review).where(Review.org_id == ctx.org_id, Review.evaluation_id == evaluation_id)
                      .order_by(Review.created_at.desc())).all()
    return [ReviewOut.model_validate(r).model_copy(update={"reviewer_name": r.reviewer.name if r.reviewer else None})
            for r in rows]
