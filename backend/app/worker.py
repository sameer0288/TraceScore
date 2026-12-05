"""Background worker: `python -m app.worker`

N threads each loop: claim a job (SKIP LOCKED) -> process it -> repeat.
A heartbeat thread marks this worker's running jobs as alive; a sweeper re-queues jobs
whose worker died. Run as many worker containers as you like - the database arbitrates.
"""
import logging
import os
import signal
import socket
import threading
import time

from app.config import get_settings
from app.db import SessionLocal, init_db
from app.services import jobs, regression

log = logging.getLogger("worker")
stop = threading.Event()


def work_loop(worker_id: str) -> None:
    s = get_settings()
    while not stop.is_set():
        db = SessionLocal()
        try:
            job = jobs.claim_next(db, worker_id)
            if job is None:
                stop.wait(s.worker_poll_seconds)
                continue
            log.info("job %s (%s) attempt %s", job.id, job.kind, job.attempts)
            jobs.process_job(db, job)
            log.info("job %s -> %s", job.id, job.status)
        except Exception:  # keep the thread alive; the sweeper recovers the job if it was left running
            log.exception("worker loop error")
            time.sleep(1)
        finally:
            db.close()


def heartbeat_loop(worker_ids: list[str]) -> None:
    last_sweep = 0.0
    while not stop.wait(10):
        db = SessionLocal()
        try:
            for wid in worker_ids:
                jobs.heartbeat(db, wid)
            if time.time() - last_sweep > 30:
                if n := jobs.recover_stale(db):
                    log.warning("recovered %s stale job(s)", n)
                if n := regression.schedule_due_runs(db):
                    log.info("started %s scheduled regression run(s)", n)
                last_sweep = time.time()
        except Exception:
            log.exception("heartbeat error")
        finally:
            db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    init_db()

    s = get_settings()
    base = f"{socket.gethostname()}-{os.getpid()}"
    ids = [f"{base}-t{i}" for i in range(s.worker_concurrency)]
    db = SessionLocal()
    log.info("startup recovery: %s stale job(s) re-queued", jobs.recover_stale(db))
    db.close()

    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    threads = [threading.Thread(target=work_loop, args=(wid,), daemon=True) for wid in ids]
    threads.append(threading.Thread(target=heartbeat_loop, args=(ids,), daemon=True))
    for t in threads:
        t.start()
    log.info("worker started with %s threads", s.worker_concurrency)
    while not stop.is_set():
        time.sleep(0.5)
    log.info("shutting down, waiting for running jobs")
    for t in threads[:-1]:
        t.join(timeout=60)


if __name__ == "__main__":
    main()
