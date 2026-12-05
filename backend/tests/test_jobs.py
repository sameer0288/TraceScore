import threading
from datetime import timedelta

from app.db import SessionLocal
from app.llm.base import LLMError
from app.models import Evaluation, Job, Role, utcnow
from app.services import evaluator, jobs
from tests.conftest import make_conversation, make_qa_setup

GOOD = ["Your annual plan is within 30 days, so I have processed a full refund. It arrives within 5 to 7 business days."]


def production(db, org, **kw):
    cfg = make_qa_setup(db, org, **kw)
    cfg.status = "production"
    db.commit()
    return cfg


def drain(db, worker="test-worker", limit=50):
    """Run queued jobs inline, like the worker loop does."""
    for _ in range(limit):
        job = jobs.claim_next(db, worker)
        if not job:
            return
        jobs.process_job(db, job)


def test_enqueue_and_process(client, db, world):
    production(db, world.org_a)
    conv = make_conversation(db, world.org_a, GOOD)
    r = client.post("/evaluations", json={"conversation_id": conv.id}, headers=world.h(Role.QUALITY_MANAGER)).json()
    assert r["status"] == "queued"
    drain(db)
    ev = db.get(Evaluation, r["evaluation_id"])
    db.refresh(ev)
    assert ev.status == "completed"
    assert db.query(Job).one().status == "succeeded"


def test_duplicate_processing_prevented(client, db, world):
    production(db, world.org_a)
    conv = make_conversation(db, world.org_a, GOOD)
    h = world.h(Role.QUALITY_MANAGER)
    first = client.post("/evaluations", json={"conversation_id": conv.id}, headers=h).json()
    second = client.post("/evaluations", json={"conversation_id": conv.id}, headers=h).json()
    assert second == {"status": "already_queued", "evaluation_id": first["evaluation_id"]}
    drain(db)
    third = client.post("/evaluations", json={"conversation_id": conv.id}, headers=h).json()
    assert third["status"] == "already_evaluated"
    forced = client.post("/evaluations", json={"conversation_id": conv.id, "force": True}, headers=h).json()
    assert forced["status"] == "queued" and forced["evaluation_id"] != first["evaluation_id"]


def test_skip_locked_never_hands_same_job_to_two_workers(db, world):
    cfg = production(db, world.org_a)
    for i in range(6):
        jobs.enqueue_evaluation(db, world.org_a.id, make_conversation(db, world.org_a, [f"Answer {i}."]).id, config=cfg)
    db.commit()
    claimed, lock = [], threading.Lock()

    def worker(n):
        s = SessionLocal()
        while job := jobs.claim_next(s, f"w{n}"):
            with lock:
                claimed.append(job.id)
        s.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(claimed) == sorted(set(claimed)) and len(claimed) == 6


def test_transient_failure_is_retried_then_gives_up(db, world, monkeypatch):
    cfg = production(db, world.org_a)

    class Down:
        name = "mock"

        def complete(self, req, timeout):
            raise LLMError("provider_unavailable", "529 overloaded", retriable=True)

    monkeypatch.setitem(evaluator.PROVIDERS, "mock", Down())
    _, ev = jobs.enqueue_evaluation(db, world.org_a.id, make_conversation(db, world.org_a, GOOD).id, config=cfg)
    db.commit()
    drain(db)
    job = db.query(Job).one()
    assert job.status == "failed" and job.attempts == job.max_attempts == 3
    assert "gave up" in job.last_error
    attempts_in_trace = {s["attempt"] for s in db.get(Evaluation, ev.id).trace}
    assert attempts_in_trace == {1, 2, 3}


def test_permanent_failure_not_retried(db, world):
    cfg = production(db, world.org_a, model="mock-broken")
    jobs.enqueue_evaluation(db, world.org_a.id, make_conversation(db, world.org_a, GOOD).id, config=cfg)
    db.commit()
    drain(db)
    job = db.query(Job).one()
    assert job.status == "failed" and job.attempts == 1


def test_manual_retry_of_failed_job(client, db, world, monkeypatch):
    cfg = production(db, world.org_a)

    class Down:
        name = "mock"

        def complete(self, req, timeout):
            raise LLMError("timeout", "slow", retriable=True)

    real = evaluator.PROVIDERS["mock"]
    monkeypatch.setitem(evaluator.PROVIDERS, "mock", Down())
    jobs.enqueue_evaluation(db, world.org_a.id, make_conversation(db, world.org_a, GOOD).id, config=cfg)
    db.commit()
    drain(db)
    job = db.query(Job).one()
    assert job.status == "failed"
    monkeypatch.setitem(evaluator.PROVIDERS, "mock", real)  # provider is back
    r = client.post("/jobs/retry-failed", headers=world.h(Role.QUALITY_MANAGER)).json()
    assert r["retried"] == 1
    drain(db)
    db.refresh(job)
    assert job.status == "succeeded" and db.get(Evaluation, job.evaluation_id).status == "completed"


def test_cancel_queued_job(client, db, world):
    production(db, world.org_a)
    conv = make_conversation(db, world.org_a, GOOD)
    h = world.h(Role.QUALITY_MANAGER)
    ev_id = client.post("/evaluations", json={"conversation_id": conv.id}, headers=h).json()["evaluation_id"]
    job = db.query(Job).one()
    assert client.post(f"/jobs/{job.id}/cancel", headers=h).json()["status"] == "cancelled"
    drain(db)
    db.expire_all()
    assert db.get(Evaluation, ev_id).status == "cancelled"
    assert client.post(f"/jobs/{job.id}/cancel", headers=h).status_code == 409


def test_cancel_running_job_stops_at_checkpoint(db, world):
    cfg = production(db, world.org_a)
    jobs.enqueue_evaluation(db, world.org_a.id, make_conversation(db, world.org_a, GOOD).id, config=cfg)
    db.commit()
    job = jobs.claim_next(db, "w1")
    jobs.cancel(db, job)  # user clicks cancel while it runs
    db.commit()
    jobs.process_job(db, job)
    assert job.status == "cancelled" and db.get(Evaluation, job.evaluation_id).status == "cancelled"


def test_stale_running_job_is_recovered(db, world):
    cfg = production(db, world.org_a)
    jobs.enqueue_evaluation(db, world.org_a.id, make_conversation(db, world.org_a, GOOD).id, config=cfg)
    db.commit()
    job = jobs.claim_next(db, "dead-worker")
    job.heartbeat_at = utcnow() - timedelta(minutes=10)  # worker died long ago
    db.commit()
    assert jobs.recover_stale(db) == 1
    assert job.status == "queued" and "heartbeat lost" in job.last_error
    drain(db)
    assert job.status == "succeeded" and job.attempts == 2


def test_batch_with_progress_and_isolation(client, db, world):
    production(db, world.org_a)
    for i in range(4):
        make_conversation(db, world.org_a, [f"Refunds take 5 to 7 business days, case {i}."])
    make_conversation(db, world.org_b, ["Other org conversation."])
    h = world.h(Role.QUALITY_MANAGER)
    r = client.post("/evaluations/batch", json={"limit": 50}, headers=h).json()
    assert r["queued"] == 4 and r["matched"] == 4
    assert client.get(f"/jobs/batches/{r['batch_id']}", headers=h).json()["done"] is False
    drain(db)
    progress = client.get(f"/jobs/batches/{r['batch_id']}", headers=h).json()
    assert progress["done"] and progress["counts"] == {"succeeded": 4}
    # re-running the batch skips everything already evaluated
    assert client.post("/evaluations/batch", json={"limit": 50}, headers=h).json()["matched"] == 0
    assert client.get(f"/jobs/batches/{r['batch_id']}", headers=world.h(Role.QUALITY_MANAGER, "b")).status_code == 404


def test_reviewer_cannot_queue_or_manage_jobs(client, db, world):
    production(db, world.org_a)
    conv = make_conversation(db, world.org_a, GOOD)
    h = world.h(Role.REVIEWER)
    assert client.post("/evaluations", json={"conversation_id": conv.id}, headers=h).status_code == 403
    assert client.get("/jobs", headers=h).status_code == 403


def test_no_production_config_is_clear_error(client, db, world):
    make_qa_setup(db, world.org_a)  # candidate only
    conv = make_conversation(db, world.org_a, GOOD)
    r = client.post("/evaluations", json={"conversation_id": conv.id}, headers=world.h(Role.QUALITY_MANAGER))
    assert r.status_code == 409 and "production" in r.json()["detail"]
