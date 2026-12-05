"""Postgres-backed job queue. No Redis/Celery: the queue lives next to the data it works on, so
enqueueing an evaluation and creating its row happen in one transaction, and SKIP LOCKED lets any
number of worker threads/processes pull work without double-processing.

Job states: queued -> running -> succeeded | failed | cancelled
- retries: transient failures (timeouts, 429, crashes) are re-queued with exponential backoff
- cancellation: queued jobs stop immediately; running jobs get cancel_requested and the pipeline
  stops at its next checkpoint
- recovery: a running job whose heartbeat went stale (worker killed) is re-queued or failed
"""
import uuid
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import EvalConfig, Evaluation, Job, utcnow
from app.services.evaluator import RETRIABLE_CODES, new_evaluation, run_evaluation

ACTIVE = ("queued", "running")


def eval_key(conversation_id: int, config_id: int | None, model: str, prompt_id: int, purpose: str,
             criteria_id: int | None = None) -> str:
    target = f"cfg{config_id}" if config_id else f"{model}:p{prompt_id}:c{criteria_id}"
    return f"eval:{purpose}:{conversation_id}:{target}"


def enqueue_evaluation(db: Session, org_id: int, conversation_id: int, *, config: EvalConfig | None = None,
                       model: str | None = None, prompt_version_id: int | None = None, criteria_version_id: int | None = None,
                       purpose: str = "production", batch_id: str | None = None, created_by: int | None = None,
                       force: bool = False, regression_run_id: int | None = None, priority: int = 0) -> tuple[str, Evaluation]:
    """Returns (status, evaluation) where status is queued | already_queued | already_evaluated."""
    ev = new_evaluation(org_id, conversation_id, config=config, model=model, prompt_version_id=prompt_version_id,
                        criteria_version_id=criteria_version_id, purpose=purpose, created_by=created_by,
                        batch_id=batch_id, regression_run_id=regression_run_id)
    key = eval_key(conversation_id, ev.config_id, ev.model, ev.prompt_version_id, purpose, ev.criteria_version_id)
    if regression_run_id:
        key += f":run{regression_run_id}"

    active = db.scalar(select(Job).where(Job.org_id == org_id, Job.idempotency_key == key, Job.status.in_(ACTIVE)))
    if active:
        return "already_queued", db.get(Evaluation, active.evaluation_id)
    if not force and purpose == "production" and ev.config_id:
        done = db.scalar(select(Evaluation).where(
            Evaluation.org_id == org_id, Evaluation.conversation_id == conversation_id, Evaluation.config_id == ev.config_id,
            Evaluation.purpose == "production", Evaluation.status == "completed").limit(1))
        if done:
            return "already_evaluated", done

    try:
        with db.begin_nested():  # savepoint: a concurrent enqueue of the same key loses cleanly
            db.add(ev)
            db.flush()
            db.add(Job(org_id=org_id, kind="evaluate", payload={"evaluation_id": ev.id}, idempotency_key=key,
                       batch_id=batch_id, evaluation_id=ev.id, created_by=created_by, priority=priority,
                       max_attempts=get_settings().job_max_attempts))
            db.flush()
    except IntegrityError:
        active = db.scalar(select(Job).where(Job.org_id == org_id, Job.idempotency_key == key, Job.status.in_(ACTIVE)))
        return "already_queued", db.get(Evaluation, active.evaluation_id) if active else None
    return "queued", ev


def enqueue_job(db: Session, org_id: int, kind: str, payload: dict, key: str, created_by: int | None = None) -> Job:
    job = Job(org_id=org_id, kind=kind, payload=payload, idempotency_key=key, created_by=created_by, max_attempts=2)
    db.add(job)
    db.flush()
    return job


def claim_next(db: Session, worker_id: str) -> Job | None:
    """Atomically take the next due job. SKIP LOCKED means two workers never get the same row."""
    job = db.scalar(select(Job).where(Job.status == "queued", Job.run_after <= utcnow())
                    .order_by(Job.priority.desc(), Job.created_at, Job.id).limit(1).with_for_update(skip_locked=True))
    if job is None:
        db.rollback()
        return None
    now = utcnow()
    job.status, job.attempts, job.locked_by, job.locked_at, job.heartbeat_at = "running", job.attempts + 1, worker_id, now, now
    db.commit()
    return job


def heartbeat(db: Session, worker_id: str) -> None:
    db.execute(update(Job).where(Job.locked_by == worker_id, Job.status == "running").values(heartbeat_at=utcnow()))
    db.commit()


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(300, get_settings().job_backoff_seconds * 2 ** (attempts - 1)))


def _finish(job: Job, status: str, error: str | None = None) -> None:
    job.status, job.last_error, job.finished_at, job.locked_by = status, error, utcnow(), None


def _requeue_or_fail(job: Job, ev: Evaluation | None, error: str) -> None:
    if job.attempts < job.max_attempts:
        job.status, job.run_after, job.last_error, job.locked_by = "queued", utcnow() + _backoff(job.attempts), error, None
        if ev:
            ev.status = "queued"
    else:
        _finish(job, "failed", f"gave up after {job.attempts} attempts: {error}")


JOB_HANDLERS: dict[str, Callable[[Session, Job], None]] = {}


def process_job(db: Session, job: Job) -> None:
    """Run one claimed job and move it to its next state."""
    if job.kind != "evaluate":
        handler = JOB_HANDLERS[job.kind]
        try:
            handler(db, job)
            _finish(job, "cancelled" if job.cancel_requested else "succeeded")
        except Exception as e:  # noqa: BLE001 - record any handler failure on the job
            db.rollback()
            _requeue_or_fail(job, None, f"{type(e).__name__}: {e}")
        db.commit()
        return

    ev = db.get(Evaluation, job.evaluation_id)

    def cancelled() -> bool:
        return bool(db.scalar(select(Job.cancel_requested).where(Job.id == job.id)))

    run_evaluation(db, ev, cancel_check=cancelled)
    if ev.status == "completed":
        _finish(job, "succeeded")
    elif ev.status == "cancelled":
        _finish(job, "cancelled", "cancelled by user")
    elif ev.error_code in RETRIABLE_CODES:
        _requeue_or_fail(job, ev, f"{ev.error_code}: {ev.error_message}")
    else:  # permanent problem (bad output, auth, bad request) - retrying would only burn tokens
        _finish(job, "failed", f"{ev.error_code}: {ev.error_message}")
    db.commit()


def cancel(db: Session, job: Job) -> Job:
    if job.status == "queued":
        _finish(job, "cancelled", "cancelled before start")
        if job.evaluation_id and (ev := db.get(Evaluation, job.evaluation_id)):
            ev.status, ev.error_code, ev.error_message = "cancelled", "cancelled", "Cancelled before start"
    elif job.status == "running":
        job.cancel_requested = True
    return job


def retry(db: Session, job: Job) -> Job:
    """Manual retry of a failed or cancelled job (fresh attempt budget)."""
    clash = db.scalar(select(Job.id).where(Job.org_id == job.org_id, Job.idempotency_key == job.idempotency_key,
                                           Job.status.in_(ACTIVE), Job.id != job.id))
    if clash:
        raise ValueError("Another job for the same work is already active")
    job.status, job.attempts, job.run_after, job.cancel_requested = "queued", 0, utcnow(), False
    job.finished_at = job.locked_by = None
    if job.evaluation_id and (ev := db.get(Evaluation, job.evaluation_id)):
        ev.status = "queued"
    return job


def recover_stale(db: Session) -> int:
    """Re-queue jobs whose worker stopped heart-beating (crash, OOM, container restart)."""
    cutoff = utcnow() - timedelta(seconds=get_settings().job_stale_seconds)
    stale = db.scalars(select(Job).where(Job.status == "running", Job.heartbeat_at < cutoff).with_for_update(skip_locked=True)).all()
    for job in stale:
        ev = db.get(Evaluation, job.evaluation_id) if job.evaluation_id else None
        _requeue_or_fail(job, ev, "worker_crash: heartbeat lost, job recovered")
        if ev and job.status == "failed":
            ev.status, ev.error_code, ev.error_message = "failed", "worker_crash", job.last_error
    db.commit()
    return len(stale)


def new_batch_id() -> str:
    return str(uuid.uuid4())


def queue_depth(db: Session, org_id: int) -> dict:
    rows = db.execute(text("SELECT status, count(*) FROM jobs WHERE org_id = :o GROUP BY status"), {"o": org_id}).all()
    return {s: c for s, c in rows}
