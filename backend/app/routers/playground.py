"""Model comparison playground: run one conversation through 1-4 evaluation configurations
(saved configs, or ad-hoc model + prompt version + criteria version, drafts allowed for testing
prompts before publishing) and compare results, latency, tokens and cost side by side.

Runs go through the normal job queue (purpose=playground, high priority), so they get the same
retries/observability and never count towards production dashboards.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Ctx, get_owned, require
from app.db import get_db
from app.llm.catalog import MODELS
from app.models import Conversation, CriteriaVersion, EvalConfig, Evaluation, PromptVersion
from app.routers.evaluations import EvaluationDetail, to_out
from app.services import jobs

router = APIRouter(prefix="/playground", tags=["playground"])


class RunConfig(BaseModel):
    config_id: int | None = None
    model: str | None = None
    prompt_version_id: int | None = None
    criteria_version_id: int | None = None

    @model_validator(mode="after")
    def one_or_other(self):
        adhoc = self.model and self.prompt_version_id and self.criteria_version_id
        if bool(self.config_id) == bool(adhoc):
            raise ValueError("give either config_id, or model + prompt_version_id + criteria_version_id")
        if self.model and self.model not in MODELS:
            raise ValueError(f"unknown model {self.model}")
        return self


class RunIn(BaseModel):
    conversation_id: int
    configs: list[RunConfig] = Field(min_length=1, max_length=4)


@router.post("/run", status_code=202)
def run(body: RunIn, ctx: Ctx = Depends(require("playground.run")), db: Session = Depends(get_db)):
    conv = get_owned(db, Conversation, body.conversation_id, ctx)
    comparison_id = jobs.new_batch_id()
    ids = []
    for rc in body.configs:
        if rc.config_id:
            status, ev = jobs.enqueue_evaluation(db, ctx.org_id, conv.id, config=get_owned(db, EvalConfig, rc.config_id, ctx),
                                                 purpose="playground", batch_id=comparison_id, created_by=ctx.user.id, priority=10)
        else:
            get_owned(db, PromptVersion, rc.prompt_version_id, ctx)  # 404 for other orgs' versions
            get_owned(db, CriteriaVersion, rc.criteria_version_id, ctx)
            status, ev = jobs.enqueue_evaluation(db, ctx.org_id, conv.id, model=rc.model, prompt_version_id=rc.prompt_version_id,
                                                 criteria_version_id=rc.criteria_version_id, purpose="playground",
                                                 batch_id=comparison_id, created_by=ctx.user.id, priority=10)
        if status == "already_queued":
            raise HTTPException(409, "The same configuration is listed twice or is already running for this conversation")
        ids.append(ev.id)
    db.commit()
    return {"comparison_id": comparison_id, "evaluation_ids": ids}


@router.get("/{comparison_id}")
def comparison(comparison_id: str, ctx: Ctx = Depends(require("playground.run")), db: Session = Depends(get_db)):
    evs = db.scalars(select(Evaluation).where(Evaluation.org_id == ctx.org_id, Evaluation.batch_id == comparison_id,
                                              Evaluation.purpose == "playground").order_by(Evaluation.id)).all()
    if not evs:
        raise HTTPException(404, "Comparison not found")
    details = [to_out(e, EvaluationDetail) for e in evs]
    done = all(e.status in ("completed", "failed", "cancelled") for e in evs)

    # side-by-side table: one row per criterion, one column per run
    keys = list(dict.fromkeys(s.criterion_key for e in evs for s in e.scores))
    rows = [{"criterion": k, "scores": [next((s.ai_score for s in e.scores if s.criterion_key == k), None) for e in evs]}
            for k in keys]
    completed = [e for e in evs if e.status == "completed"]
    summary = {
        "done": done,
        "verdicts_agree": len({e.passed for e in completed}) <= 1 if completed else None,
        "violations_agree": len({e.has_violation for e in completed}) <= 1 if completed else None,
        "score_spread": round(max(e.overall_score for e in completed) - min(e.overall_score for e in completed), 1)
        if len(completed) > 1 else None,
        "cheapest_id": min(completed, key=lambda e: e.cost_usd).id if completed else None,
        "fastest_id": min(completed, key=lambda e: e.latency_ms or 0).id if completed else None,
    }
    return {"comparison_id": comparison_id, "conversation_id": evs[0].conversation_id, "summary": summary,
            "criteria_table": rows, "runs": details}
