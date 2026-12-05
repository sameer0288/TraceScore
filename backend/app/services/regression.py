"""Regression testing of model configurations against reference datasets, and the quality gate
that decides whether a configuration may be promoted to production.

Positive class = "conversation contains a policy violation". For a QA tool the expensive mistake
is calling a violating conversation compliant (a false negative), so violation recall is the
headline metric, and a candidate may not lose recall relative to the current production config.
"""
from concurrent.futures import ThreadPoolExecutor
from statistics import mean

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import DEFAULT_ORG_SETTINGS, Alert, DatasetItem, EvalConfig, Evaluation, Job, Organization, RegressionRun, utcnow
from app.services import jobs
from app.services.evaluator import new_evaluation, run_evaluation

PARALLEL_EVALS = 3


def _ratio(num: int, den: int) -> float:
    return round(num / den, 4) if den else 1.0  # nothing to find / nothing flagged = no misses


def compute_metrics(items: list[DatasetItem], evals: dict[int, Evaluation], human: dict[int, bool] | None = None) -> dict:
    """items: reference items; evals: conversation_id -> evaluation; human: conversation_id -> human 'passed' verdict."""
    tp = fp = fn = tn = 0
    errors, latencies, costs, tokens, rows = [], [], [], [], []
    category_hits = category_total = 0
    human_agree = human_total = 0
    for it in items:
        ev = evals.get(it.conversation_id)
        expected_violation = not it.expected_compliant
        row = {"item_id": it.id, "conversation_id": it.conversation_id, "label": it.label,
               "expected_compliant": it.expected_compliant, "expected_score": it.expected_score,
               "evaluation_id": ev.id if ev else None, "status": ev.status if ev else "missing"}
        if not ev or ev.status != "completed":
            errors.append(it.id)
            rows.append({**row, "correct": False})
            continue
        latencies.append(ev.latency_ms or 0)
        costs.append(ev.cost_usd or 0)
        tokens.append((ev.input_tokens or 0) + (ev.output_tokens or 0))
        pred = bool(ev.has_violation)
        tp += pred and expected_violation
        fp += pred and not expected_violation
        fn += (not pred) and expected_violation
        tn += (not pred) and not expected_violation
        if it.expected_violations:
            found = {f.category for f in ev.findings if f.kind == "claim" and f.policy_violation}
            category_total += len(it.expected_violations)
            category_hits += len(set(it.expected_violations) & found)
        if human and it.conversation_id in human:
            human_total += 1
            human_agree += bool(ev.passed) == human[it.conversation_id]
        rows.append({**row, "predicted_violation": pred, "predicted_score": ev.overall_score,
                     "score_error": round(abs(ev.overall_score - it.expected_score), 1) if it.expected_score is not None else None,
                     "correct": pred == expected_violation})

    done = tp + fp + fn + tn
    score_errors = [r["score_error"] for r in rows if r.get("score_error") is not None]
    precision, recall = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    return {
        "items": len(items), "completed": done, "failed": len(errors),
        "failure_rate": round(len(errors) / len(items), 4) if items else 0.0,
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "accuracy": _ratio(tp + tn, done),
        "violation_precision": precision,
        "violation_recall": recall,
        "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0,
        "score_mae": round(mean(score_errors), 2) if score_errors else None,
        "category_recall": _ratio(category_hits, category_total) if category_total else None,
        "human_agreement": _ratio(human_agree, human_total) if human_total else None,
        "human_compared": human_total,
        "avg_latency_ms": round(mean(latencies)) if latencies else None,
        "p95_latency_ms": sorted(latencies)[int(0.95 * (len(latencies) - 1))] if latencies else None,
        "total_cost_usd": round(sum(costs), 6),
        "cost_per_eval_usd": round(mean(costs), 6) if costs else None,
        "avg_tokens": round(mean(tokens)) if tokens else None,
        "rows": rows,
    }


def evaluate_gate(candidate: dict, baseline: dict | None, thresholds: dict) -> dict:
    t = {**DEFAULT_ORG_SETTINGS["gate"], **thresholds}
    checks = [
        ("violation_recall", candidate["violation_recall"], ">=", t["min_violation_recall"]),
        ("violation_precision", candidate["violation_precision"], ">=", t["min_violation_precision"]),
        ("accuracy", candidate["accuracy"], ">=", t["min_accuracy"]),
        ("failure_rate", candidate["failure_rate"], "<=", t["max_failure_rate"]),
    ]
    if candidate["score_mae"] is not None:
        checks.append(("score_mae", candidate["score_mae"], "<=", t["max_score_mae"]))
    if baseline:
        drop = round(baseline["violation_recall"] - candidate["violation_recall"], 4)
        checks.append(("recall_drop_vs_baseline", drop, "<=", t["max_recall_drop_vs_baseline"]))
    out = [{"metric": m, "value": v, "op": op, "threshold": th, "passed": v >= th if op == ">=" else v <= th}
           for m, v, op, th in checks]
    return {"passed": all(c["passed"] for c in out), "checks": out,
            "failures": [f"{c['metric']} {c['value']} (needs {c['op']} {c['threshold']})" for c in out if not c["passed"]]}


def _run_one(ev_id: int) -> None:
    db = SessionLocal()  # one session per thread
    try:
        run_evaluation(db, db.get(Evaluation, ev_id))
    finally:
        db.close()


def _evaluate_config(db: Session, run: RegressionRun, cfg: EvalConfig, items: list[DatasetItem]) -> dict[int, Evaluation]:
    created = []
    for it in items:
        ev = new_evaluation(run.org_id, it.conversation_id, config=cfg, purpose="regression", regression_run_id=run.id)
        db.add(ev)
        created.append(ev)
    db.commit()
    with ThreadPoolExecutor(PARALLEL_EVALS) as pool:
        list(pool.map(_run_one, [e.id for e in created]))
    db.expire_all()
    return {e.conversation_id: db.get(Evaluation, e.id) for e in created}


def promote(db: Session, cfg: EvalConfig) -> None:
    current = db.scalar(select(EvalConfig).where(EvalConfig.org_id == cfg.org_id, EvalConfig.status == "production"))
    if current and current.id != cfg.id:
        current.status = "candidate"  # stays available for rollback
        db.flush()
    cfg.status, cfg.promoted_at = "production", utcnow()


def latest_gate_for(db: Session, cfg: EvalConfig) -> RegressionRun | None:
    return db.scalar(select(RegressionRun).where(RegressionRun.org_id == cfg.org_id, RegressionRun.candidate_config_id == cfg.id,
                                                 RegressionRun.status == "completed").order_by(RegressionRun.id.desc()).limit(1))


def execute_run(db: Session, run: RegressionRun) -> RegressionRun:
    run.status = "running"
    db.commit()
    items = db.scalars(select(DatasetItem).where(DatasetItem.dataset_id == run.dataset_id, DatasetItem.org_id == run.org_id)).all()
    if not items:
        run.status, run.error, run.finished_at = "failed", "Dataset has no items", utcnow()
        db.commit()
        return run

    # human verdicts from reviewed production evaluations of the same conversations
    human = dict(db.execute(select(Evaluation.conversation_id, Evaluation.human_passed).where(
        Evaluation.org_id == run.org_id, Evaluation.purpose == "production", Evaluation.human_passed.is_not(None),
        Evaluation.conversation_id.in_([i.conversation_id for i in items]))).all())

    cand = compute_metrics(items, _evaluate_config(db, run, run.candidate, items), human)
    base = compute_metrics(items, _evaluate_config(db, run, run.baseline, items), human) if run.baseline else None
    gate = evaluate_gate(cand, base, run.thresholds)
    run.metrics = {"candidate": cand, "baseline": base}
    run.gate = gate
    if gate["passed"] and run.auto_promote:
        promote(db, run.candidate)
        run.promoted = True
    if not gate["passed"]:
        db.add(Alert(org_id=run.org_id, kind="regression_gate_failed", severity="critical",
                     message=f"'{run.candidate.name}' failed the quality gate: " + "; ".join(gate["failures"]),
                     data={"regression_run_id": run.id, "config_id": run.candidate_config_id}))
    run.status, run.finished_at = "completed", utcnow()
    db.commit()
    return run


def create_run(db: Session, org_id: int, dataset_id: int, candidate: EvalConfig, baseline: EvalConfig | None,
               created_by: int | None, auto_promote: bool = False, triggered_by: str = "manual",
               enqueue: bool = True) -> RegressionRun:
    org = db.get(Organization, org_id)
    run = RegressionRun(org_id=org_id, dataset_id=dataset_id, candidate_config_id=candidate.id,
                        baseline_config_id=baseline.id if baseline and baseline.id != candidate.id else None,
                        thresholds=(org.settings or {}).get("gate", DEFAULT_ORG_SETTINGS["gate"]),
                        auto_promote=auto_promote, triggered_by=triggered_by, created_by=created_by)
    db.add(run)
    db.flush()
    if enqueue:  # the seeder runs regressions inline instead
        jobs.enqueue_job(db, org_id, "regression", {"regression_run_id": run.id}, key=f"regression:{run.id}", created_by=created_by)
    return run


def _handle_job(db: Session, job: Job) -> None:
    execute_run(db, db.get(RegressionRun, job.payload["regression_run_id"]))


jobs.JOB_HANDLERS["regression"] = _handle_job


def schedule_due_runs(db: Session) -> int:
    """Scheduled regression testing: orgs can set settings.regression_schedule =
    {"dataset_id": 1, "interval_hours": 24}; the production config is re-tested on that cadence."""
    started = 0
    for org in db.scalars(select(Organization)).all():
        sched = (org.settings or {}).get("regression_schedule")
        if not sched or not sched.get("dataset_id"):
            continue
        prod = db.scalar(select(EvalConfig).where(EvalConfig.org_id == org.id, EvalConfig.status == "production"))
        last = db.scalar(select(RegressionRun.created_at).where(RegressionRun.org_id == org.id,
                                                                 RegressionRun.triggered_by == "schedule")
                         .order_by(RegressionRun.id.desc()).limit(1))
        if prod and (last is None or (utcnow() - last).total_seconds() > sched.get("interval_hours", 24) * 3600):
            create_run(db, org.id, sched["dataset_id"], prod, None, None, triggered_by="schedule")
            started += 1
    db.commit()
    return started
