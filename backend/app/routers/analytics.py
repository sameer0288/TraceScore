"""Dashboard, analytics reports and AI observability.

Production numbers only count purpose='production' evaluations; token and cost totals include
playground and regression runs too, because those are real spend.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import mean

from fastapi import APIRouter, Depends
from sqlalchemy import Date, and_, cast, func, select
from sqlalchemy.orm import Session

from app.auth import Ctx, require
from app.db import get_db
from app.models import Alert, Conversation, EvalConfig, Evaluation, EvaluationScore, Finding, utcnow
from app.routers.evaluations import scoped_evaluations, to_out
from app.services import jobs

router = APIRouter(tags=["analytics"])


def _prod(ctx: Ctx):
    return scoped_evaluations(ctx).where(Evaluation.purpose == "production")


def _r(v, n=1):
    return round(float(v), n) if v is not None else None


@router.get("/dashboard")
def dashboard(ctx: Ctx = Depends(require("dashboard.read")), db: Session = Depends(get_db)):
    convs = select(Conversation.id).where(Conversation.org_id == ctx.org_id, Conversation.is_reference.is_(False))
    if ctx.is_agent:
        convs = convs.where(Conversation.agent_id == ctx.user.id)
    done = _prod(ctx).where(Evaluation.status == "completed").subquery()
    stats = db.execute(select(
        func.count(func.distinct(done.c.conversation_id)), func.count(), func.avg(done.c.overall_score),
        func.count().filter(done.c.has_violation.is_(True)), func.count().filter(done.c.review_status == "pending"),
        func.count().filter(done.c.human_passed.is_not(None)),
        func.count().filter(and_(done.c.human_passed.is_not(None), done.c.human_passed == done.c.passed)),
        func.avg(func.abs(done.c.overall_score - done.c.human_overall_score)),
        func.avg(done.c.latency_ms), func.count().filter(done.c.passed.is_(True)),
    ).select_from(done)).one()
    evaluated, n_done, avg_score, violations, pending, reviewed, agree, mae, latency, passed = stats

    spend_q = scoped_evaluations(ctx).subquery()
    spend = db.execute(select(spend_q.c.purpose, func.sum(spend_q.c.input_tokens), func.sum(spend_q.c.output_tokens),
                              func.sum(spend_q.c.cost_usd)).group_by(spend_q.c.purpose)).all()
    by_purpose = {p: {"input_tokens": int(i or 0), "output_tokens": int(o or 0), "cost_usd": round(float(c or 0), 4)}
                  for p, i, o, c in spend}

    # finding-level precision of AI violation flags, as judged by reviewers
    fq = (select(Finding.human_decision, func.count()).join(Evaluation, Evaluation.id == Finding.evaluation_id)
          .where(Finding.org_id == ctx.org_id, Finding.policy_violation.is_(True), Finding.human_decision.is_not(None),
                 Evaluation.purpose == "production").group_by(Finding.human_decision))
    fd = dict(db.execute(fq).all())

    since = utcnow() - timedelta(days=30)
    trend = db.execute(select(cast(done.c.created_at, Date), func.count(), func.avg(done.c.overall_score),
                              func.count().filter(done.c.has_violation.is_(True)))
                       .where(done.c.created_at >= since).group_by(cast(done.c.created_at, Date))
                       .order_by(cast(done.c.created_at, Date))).all()
    recent = db.scalars(_prod(ctx).where(Evaluation.status == "completed", Evaluation.has_violation.is_(True))
                        .order_by(Evaluation.created_at.desc()).limit(5)).all()
    return {
        "total_conversations": db.scalar(select(func.count()).select_from(convs.subquery())),
        "evaluated_conversations": evaluated,
        "completed_evaluations": n_done,
        "pending_reviews": pending,
        "average_quality_score": _r(avg_score),
        "pass_rate": _r(passed / n_done * 100) if n_done else None,
        "potential_violations": violations,
        "human_reviewed": reviewed,
        "ai_accuracy": {
            "verdict_agreement": _r(agree / reviewed * 100) if reviewed else None,
            "score_mae_vs_human": _r(mae),
            "violation_flag_precision": _r(fd.get("approved", 0) / (fd.get("approved", 0) + fd.get("rejected", 0)) * 100)
            if fd else None,
        },
        "tokens": {"input": sum(v["input_tokens"] for v in by_purpose.values()),
                   "output": sum(v["output_tokens"] for v in by_purpose.values()), "by_purpose": by_purpose},
        "estimated_cost_usd": round(sum(v["cost_usd"] for v in by_purpose.values()), 4),
        "average_latency_ms": _r(latency, 0),
        "queue": jobs.queue_depth(db, ctx.org_id),
        "unread_alerts": db.scalar(select(func.count()).where(Alert.org_id == ctx.org_id, Alert.is_read.is_(False))),
        "trend": [{"date": d.isoformat(), "count": c, "avg_score": _r(s), "violations": v} for d, c, s, v in trend],
        "recent_violations": [to_out(e) for e in recent],
    }


@router.get("/analytics")
def analytics(date_from: datetime | None = None, date_to: datetime | None = None, channel: str | None = None,
              criterion: str | None = None, config_id: int | None = None, model: str | None = None,
              ctx: Ctx = Depends(require("analytics.read")), db: Session = Depends(get_db)):
    q = _prod(ctx).where(Evaluation.status.in_(("completed", "failed")))
    if date_from:
        q = q.where(Evaluation.created_at >= date_from)
    if date_to:
        q = q.where(Evaluation.created_at <= date_to)
    if channel:
        q = q.where(Conversation.channel == channel)
    if config_id:
        q = q.where(Evaluation.config_id == config_id)
    if model:
        q = q.where(Evaluation.model == model)
    evs = db.scalars(q.order_by(Evaluation.created_at)).all()
    ok = [e for e in evs if e.status == "completed"]
    ids = [e.id for e in ok]
    scores = db.scalars(select(EvaluationScore).where(EvaluationScore.evaluation_id.in_(ids))).all() if ids else []
    findings = db.scalars(select(Finding).where(Finding.evaluation_id.in_(ids))).all() if ids else []

    # quality trend (overall, or a single criterion when filtered)
    crit_pct = {s.evaluation_id: s.ai_percent for s in scores if criterion and s.criterion_key == criterion}
    per_day = defaultdict(list)
    for e in ok:
        per_day[e.created_at.date().isoformat()].append(e)
    trend = []
    for d, es in sorted(per_day.items()):
        vals = [crit_pct[e.id] for e in es if e.id in crit_pct] if criterion else [e.overall_score for e in es]
        trend.append({"date": d, "count": len(es), "avg_score": _r(mean(vals)) if vals else None,
                      "pass_rate": _r(sum(bool(e.passed) for e in es) / len(es) * 100),
                      "violations": sum(bool(e.has_violation) for e in es)})

    topics, sentiment = Counter(), Counter()
    for e in ok:
        out = (e.result or {}).get("output", {})
        topics.update(t.lower() for t in out.get("complaint_topics", []))
        sentiment[out.get("customer_sentiment", "neutral")] += 1

    issues = defaultdict(lambda: {"count": 0, "contradicted": 0, "unsupported": 0, "confirmed_by_human": 0,
                                  "rejected_by_human": 0, "example": None})
    for f in findings:
        if f.kind == "claim" and f.policy_violation:
            row = issues[f.category or "general"]
            row["count"] += 1
            row["contradicted"] += f.verdict == "contradicted"
            row["confirmed_by_human"] += f.human_decision == "approved"
            row["rejected_by_human"] += f.human_decision == "rejected"
            row["example"] = row["example"] or f.text
        elif f.kind == "claim" and f.verdict in ("unsupported", "insufficient_evidence"):
            issues[f.category or "general"]["unsupported"] += 1
    verdicts = Counter(f.verdict for f in findings if f.kind == "claim")

    by_crit = defaultdict(list)
    for s in scores:
        if s.human_score is not None:
            by_crit[s.criterion_key].append(s)
    disagreement = [{"criterion": k, "reviewed": len(v), "overridden": sum(s.human_score != s.ai_score for s in v),
                     "override_rate": _r(sum(s.human_score != s.ai_score for s in v) / len(v) * 100),
                     "mean_abs_diff_points": _r(mean(abs(s.human_score - s.ai_score) * 25 for s in v))}
                    for k, v in sorted(by_crit.items())]
    reviewed = [e for e in ok if e.human_passed is not None]

    cost_day = defaultdict(lambda: {"cost_usd": 0.0, "tokens": 0, "count": 0})
    for e in evs:
        row = cost_day[e.created_at.date().isoformat()]
        row["cost_usd"] += e.cost_usd or 0
        row["tokens"] += (e.input_tokens or 0) + (e.output_tokens or 0)
        row["count"] += 1

    configs = {c.id: c for c in db.scalars(select(EvalConfig).where(EvalConfig.org_id == ctx.org_id)).all()}
    by_model = defaultdict(list)
    for e in evs:
        by_model[(e.config_id, e.model)].append(e)
    models = []
    for (cid, m), es in by_model.items():
        good = [e for e in es if e.status == "completed"]
        lat = sorted(e.latency_ms or 0 for e in good)
        rv = [e for e in good if e.human_passed is not None]
        models.append({
            "config_id": cid, "config_name": configs[cid].name if cid in configs else "ad-hoc", "model": m,
            "evaluations": len(es), "failure_rate": _r((len(es) - len(good)) / len(es) * 100),
            "avg_score": _r(mean(e.overall_score for e in good)) if good else None,
            "pass_rate": _r(sum(bool(e.passed) for e in good) / len(good) * 100) if good else None,
            "violation_rate": _r(sum(bool(e.has_violation) for e in good) / len(good) * 100) if good else None,
            "avg_latency_ms": _r(mean(lat), 0) if lat else None,
            "p95_latency_ms": lat[int(0.95 * (len(lat) - 1))] if lat else None,
            "cost_per_eval_usd": round(mean(e.cost_usd for e in good), 6) if good else None,
            "human_agreement": _r(sum(e.passed == e.human_passed for e in rv) / len(rv) * 100) if rv else None,
        })

    return {
        "filters": {"date_from": date_from, "date_to": date_to, "channel": channel, "criterion": criterion,
                    "config_id": config_id, "model": model},
        "evaluations": len(evs),
        "quality_trend": trend,
        "recurring_complaints": [{"topic": t, "count": c} for t, c in topics.most_common(12)],
        "sentiment": dict(sentiment),
        "compliance_issues": sorted(({"category": k, **v} for k, v in issues.items()), key=lambda r: -r["count"]),
        "claim_verdicts": dict(verdicts),
        "review_disagreement": {
            "reviewed": len(reviewed),
            "verdict_agreement": _r(sum(e.passed == e.human_passed for e in reviewed) / len(reviewed) * 100) if reviewed else None,
            "score_mae": _r(mean(abs(e.overall_score - e.human_overall_score) for e in reviewed)) if reviewed else None,
            "by_criterion": disagreement,
        },
        "costs": [{"date": d, **{k: round(v, 4) if k == "cost_usd" else v for k, v in row.items()}} for d, row in sorted(cost_day.items())],
        "model_performance": sorted(models, key=lambda r: -r["evaluations"]),
    }


@router.get("/observability/summary")
def observability(ctx: Ctx = Depends(require("observability.read")), db: Session = Depends(get_db)):
    """Health of the AI pipeline over the last 500 executions (all purposes)."""
    evs = db.scalars(scoped_evaluations(ctx).where(Evaluation.status.in_(("completed", "failed", "cancelled")))
                     .order_by(Evaluation.id.desc()).limit(500)).all()
    stage_ms, retries, fallbacks, repairs = defaultdict(list), 0, 0, 0
    for e in evs:
        for st in e.trace or []:
            stage_ms[st["stage"]].append(st.get("ms", 0))
            retries += st["stage"] == "llm_call" and st["status"] == "error"
            fallbacks += st["stage"] == "fallback"
            repairs += st["stage"] == "parse_repair"
    return {
        "executions": len(evs),
        "status": dict(Counter(e.status for e in evs)),
        "error_codes": dict(Counter(e.error_code for e in evs if e.error_code)),
        "providers": dict(Counter(f"{e.provider}/{e.model_used or e.model}" for e in evs)),
        "llm_call_errors_retried": retries, "fallbacks_used": fallbacks, "output_repairs": repairs,
        "injections_flagged": sum(e.injection_detected for e in evs),
        "stage_latency_ms": {k: {"avg": _r(mean(v), 0), "max": max(v)} for k, v in stage_ms.items()},
    }
