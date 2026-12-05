"""Queue evaluations (single and batch) and manage background jobs."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Ctx, get_owned, require
from app.db import get_db
from app.models import Conversation, EvalConfig, Evaluation, Job
from app.routers.conversations import scoped_conversations
from app.routers.schemas import ORM
from app.services import jobs

router = APIRouter(tags=["jobs"])


def production_config(db: Session, org_id: int, config_id: int | None) -> EvalConfig:
    if config_id:
        cfg = db.scalar(select(EvalConfig).where(EvalConfig.id == config_id, EvalConfig.org_id == org_id))
    else:
        cfg = db.scalar(select(EvalConfig).where(EvalConfig.org_id == org_id, EvalConfig.status == "production"))
    if not cfg:
        raise HTTPException(404 if config_id else 409, "Model configuration not found" if config_id
                            else "No production model configuration. Create one and promote it first.")
    if cfg.status == "retired":
        raise HTTPException(409, "This configuration is retired")
    return cfg


class EnqueueIn(BaseModel):
    conversation_id: int
    config_id: int | None = None
    force: bool = False  # re-evaluate even if a completed evaluation exists


@router.post("/evaluations", status_code=202)
def enqueue_one(body: EnqueueIn, ctx: Ctx = Depends(require("evaluations.run")), db: Session = Depends(get_db)):
    conv = get_owned(db, Conversation, body.conversation_id, ctx)
    cfg = production_config(db, ctx.org_id, body.config_id)
    status, ev = jobs.enqueue_evaluation(db, ctx.org_id, conv.id, config=cfg, created_by=ctx.user.id, force=body.force)
    db.commit()
    return {"status": status, "evaluation_id": ev.id if ev else None}


class BatchIn(BaseModel):
    conversation_ids: list[int] | None = Field(default=None, max_length=1000)
    config_id: int | None = None
    channel: str | None = None
    only_unevaluated: bool = True
    date_from: datetime | None = None
    date_to: datetime | None = None
    limit: int = Field(default=100, ge=1, le=1000)
    force: bool = False


@router.post("/evaluations/batch", status_code=202)
def enqueue_batch(body: BatchIn, ctx: Ctx = Depends(require("evaluations.run")), db: Session = Depends(get_db)):
    cfg = production_config(db, ctx.org_id, body.config_id)
    q = scoped_conversations(ctx).where(Conversation.is_reference.is_(False))
    if body.conversation_ids:
        q = q.where(Conversation.id.in_(body.conversation_ids))
    if body.channel:
        q = q.where(Conversation.channel == body.channel)
    if body.date_from:
        q = q.where(Conversation.started_at >= body.date_from)
    if body.date_to:
        q = q.where(Conversation.started_at <= body.date_to)
    if body.only_unevaluated and not body.force:
        done = select(Evaluation.conversation_id).where(Evaluation.org_id == ctx.org_id, Evaluation.config_id == cfg.id,
                                                        Evaluation.purpose == "production", Evaluation.status == "completed")
        q = q.where(Conversation.id.not_in(done))
    convs = db.scalars(q.order_by(Conversation.id).limit(body.limit)).all()
    batch_id = jobs.new_batch_id()
    counts = {"queued": 0, "already_queued": 0, "already_evaluated": 0}
    for conv in convs:
        status, _ = jobs.enqueue_evaluation(db, ctx.org_id, conv.id, config=cfg, batch_id=batch_id,
                                            created_by=ctx.user.id, force=body.force)
        counts[status] += 1
    db.commit()
    return {"batch_id": batch_id, "config_id": cfg.id, "matched": len(convs), **counts}


class JobOut(ORM):
    id: int
    kind: str
    status: str
    attempts: int
    max_attempts: int
    run_after: datetime
    batch_id: str | None
    evaluation_id: int | None
    cancel_requested: bool
    locked_by: str | None
    heartbeat_at: datetime | None
    last_error: str | None
    created_at: datetime
    finished_at: datetime | None
    payload: dict


@router.get("/jobs")
def list_jobs(status: str | None = None, kind: str | None = None, batch_id: str | None = None,
              limit: int = Query(50, le=200), offset: int = 0,
              ctx: Ctx = Depends(require("jobs.manage")), db: Session = Depends(get_db)):
    q = select(Job).where(Job.org_id == ctx.org_id)
    for col, val in ((Job.status, status), (Job.kind, kind), (Job.batch_id, batch_id)):
        if val:
            q = q.where(col == val)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "counts": jobs.queue_depth(db, ctx.org_id), "items": [JobOut.model_validate(j) for j in rows]}


@router.get("/jobs/batches/{batch_id}")
def batch_progress(batch_id: str, ctx: Ctx = Depends(require("jobs.manage")), db: Session = Depends(get_db)):
    rows = db.execute(select(Job.status, func.count()).where(Job.org_id == ctx.org_id, Job.batch_id == batch_id)
                      .group_by(Job.status)).all()
    if not rows:
        raise HTTPException(404, "Batch not found")
    counts = dict(rows)
    total = sum(counts.values())
    finished = sum(counts.get(s, 0) for s in ("succeeded", "failed", "cancelled"))
    return {"batch_id": batch_id, "total": total, "finished": finished, "done": finished == total, "counts": counts}


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: int, ctx: Ctx = Depends(require("jobs.manage")), db: Session = Depends(get_db)):
    job = get_owned(db, Job, job_id, ctx)
    if job.status not in jobs.ACTIVE:
        raise HTTPException(409, f"Job is already {job.status}")
    jobs.cancel(db, job)
    db.commit()
    return job


@router.post("/jobs/batches/{batch_id}/cancel")
def cancel_batch(batch_id: str, ctx: Ctx = Depends(require("jobs.manage")), db: Session = Depends(get_db)):
    active = db.scalars(select(Job).where(Job.org_id == ctx.org_id, Job.batch_id == batch_id, Job.status.in_(jobs.ACTIVE))).all()
    for job in active:
        jobs.cancel(db, job)
    db.commit()
    return {"cancelled_or_requested": len(active)}


@router.post("/jobs/{job_id}/retry", response_model=JobOut)
def retry_job(job_id: int, ctx: Ctx = Depends(require("jobs.manage")), db: Session = Depends(get_db)):
    job = get_owned(db, Job, job_id, ctx)
    if job.status not in ("failed", "cancelled"):
        raise HTTPException(409, "Only failed or cancelled jobs can be retried")
    try:
        jobs.retry(db, job)
    except ValueError as e:
        raise HTTPException(409, str(e))
    db.commit()
    return job


@router.post("/jobs/retry-failed")
def retry_all_failed(ctx: Ctx = Depends(require("jobs.manage")), db: Session = Depends(get_db)):
    """Failed-job recovery: put every failed job of this org back in the queue."""
    retried = 0
    for job in db.scalars(select(Job).where(Job.org_id == ctx.org_id, Job.status == "failed")).all():
        try:
            jobs.retry(db, job)
            retried += 1
        except ValueError:
            continue
    db.commit()
    return {"retried": retried}
