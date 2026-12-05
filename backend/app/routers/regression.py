"""Reference datasets, regression runs, promotion gate and quality alerts."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Ctx, get_owned, require
from app.db import get_db
from app.models import Alert, Conversation, Dataset, DatasetItem, EvalConfig, Evaluation, RegressionRun
from app.routers.conversations import agent_lookup, store_conversation
from app.routers.schemas import ORM
from app.routers.versions import config_out
from app.services import regression
from app.services.ingest import ParsedConversation

router = APIRouter(tags=["regression"])


# ---------- datasets ----------

class DatasetIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = None


class ItemIn(BaseModel):
    conversation_id: int | None = None
    transcript: ParsedConversation | None = None  # creates a new reference-only conversation
    label: str | None = Field(default=None, max_length=40)
    expected_compliant: bool
    expected_score: float | None = Field(default=None, ge=0, le=100)
    expected_violations: list[str] = []
    expected_evidence: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.conversation_id) == bool(self.transcript):
            raise ValueError("give either conversation_id or transcript")
        return self


class ItemOut(ORM):
    id: int
    conversation_id: int
    label: str | None
    expected_compliant: bool
    expected_score: float | None
    expected_violations: list
    expected_evidence: str | None
    notes: str | None
    subject: str | None = None
    channel: str | None = None


class DatasetOut(ORM):
    id: int
    name: str
    description: str | None
    created_at: datetime
    item_count: int = 0


def item_out(it: DatasetItem) -> ItemOut:
    return ItemOut.model_validate(it).model_copy(update={"subject": it.conversation.subject, "channel": it.conversation.channel})


@router.get("/datasets", response_model=list[DatasetOut])
def list_datasets(ctx: Ctx = Depends(require("datasets.read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(Dataset).where(Dataset.org_id == ctx.org_id).order_by(Dataset.id)).all()
    counts = dict(db.execute(select(DatasetItem.dataset_id, func.count()).where(DatasetItem.org_id == ctx.org_id)
                             .group_by(DatasetItem.dataset_id)).all())
    return [DatasetOut.model_validate(d).model_copy(update={"item_count": counts.get(d.id, 0)}) for d in rows]


@router.post("/datasets", response_model=DatasetOut, status_code=201)
def create_dataset(body: DatasetIn, ctx: Ctx = Depends(require("datasets.write")), db: Session = Depends(get_db)):
    ds = Dataset(org_id=ctx.org_id, created_by=ctx.user.id, **body.model_dump())
    db.add(ds)
    db.commit()
    return ds


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: int, ctx: Ctx = Depends(require("datasets.read")), db: Session = Depends(get_db)):
    ds = get_owned(db, Dataset, dataset_id, ctx)
    return {**DatasetOut.model_validate(ds).model_dump(), "item_count": len(ds.items), "items": [item_out(i) for i in ds.items]}


@router.post("/datasets/{dataset_id}/items", response_model=ItemOut, status_code=201)
def add_item(dataset_id: int, body: ItemIn, ctx: Ctx = Depends(require("datasets.write")), db: Session = Depends(get_db)):
    ds = get_owned(db, Dataset, dataset_id, ctx)
    if body.transcript:
        conv = store_conversation(db, ctx.org_id, body.transcript, "json", agent_lookup(db, ctx.org_id), is_reference=True)
        if conv is None:
            raise HTTPException(409, "This transcript already exists; add it by conversation_id")
        db.flush()
    else:
        conv = get_owned(db, Conversation, body.conversation_id, ctx)
    if db.scalar(select(DatasetItem.id).where(DatasetItem.dataset_id == ds.id, DatasetItem.conversation_id == conv.id)):
        raise HTTPException(409, "Conversation is already in this dataset")
    item = DatasetItem(org_id=ctx.org_id, dataset_id=ds.id, conversation_id=conv.id,
                       **body.model_dump(exclude={"conversation_id", "transcript"}))
    db.add(item)
    db.commit()
    return item_out(item)


@router.post("/datasets/{dataset_id}/items/from-review/{evaluation_id}", response_model=ItemOut, status_code=201)
def add_from_review(dataset_id: int, evaluation_id: int, ctx: Ctx = Depends(require("datasets.write")),
                    db: Session = Depends(get_db)):
    """Turn a human-reviewed evaluation into a reference item (the human verdict becomes the expected answer)."""
    ds = get_owned(db, Dataset, dataset_id, ctx)
    ev = get_owned(db, Evaluation, evaluation_id, ctx)
    if ev.human_overall_score is None:
        raise HTTPException(409, "Evaluation has not been reviewed yet")
    violations = [f for f in ev.findings if f.kind == "claim" and f.policy_violation and f.human_decision != "rejected"]
    if db.scalar(select(DatasetItem.id).where(DatasetItem.dataset_id == ds.id, DatasetItem.conversation_id == ev.conversation_id)):
        raise HTTPException(409, "Conversation is already in this dataset")
    item = DatasetItem(org_id=ctx.org_id, dataset_id=ds.id, conversation_id=ev.conversation_id, label="human_reviewed",
                       expected_compliant=not violations, expected_score=ev.human_overall_score,
                       expected_violations=sorted({f.category for f in violations}),
                       notes=f"from review of evaluation {ev.id}")
    db.add(item)
    db.commit()
    return item_out(item)


@router.delete("/datasets/{dataset_id}/items/{item_id}", status_code=204)
def delete_item(dataset_id: int, item_id: int, ctx: Ctx = Depends(require("datasets.write")), db: Session = Depends(get_db)):
    item = get_owned(db, DatasetItem, item_id, ctx)
    if item.dataset_id != dataset_id:
        raise HTTPException(404, "DatasetItem not found")
    db.delete(item)
    db.commit()


# ---------- regression runs ----------

class RunIn(BaseModel):
    dataset_id: int
    candidate_config_id: int
    baseline_config_id: int | None = None  # default: current production config
    auto_promote: bool = False


class RunOut(ORM):
    id: int
    dataset_id: int
    candidate_config_id: int
    baseline_config_id: int | None
    status: str
    auto_promote: bool
    triggered_by: str
    thresholds: dict
    metrics: dict | None
    gate: dict | None
    promoted: bool
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    dataset_name: str | None = None
    candidate_name: str | None = None
    baseline_name: str | None = None


def run_out(r: RegressionRun) -> RunOut:
    return RunOut.model_validate(r).model_copy(update={
        "dataset_name": r.dataset.name, "candidate_name": r.candidate.name,
        "baseline_name": r.baseline.name if r.baseline else None})


@router.post("/regression/runs", response_model=RunOut, status_code=202)
def start_run(body: RunIn, ctx: Ctx = Depends(require("regression.run")), db: Session = Depends(get_db)):
    get_owned(db, Dataset, body.dataset_id, ctx)
    cand = get_owned(db, EvalConfig, body.candidate_config_id, ctx)
    base = get_owned(db, EvalConfig, body.baseline_config_id, ctx) if body.baseline_config_id else \
        db.scalar(select(EvalConfig).where(EvalConfig.org_id == ctx.org_id, EvalConfig.status == "production"))
    if body.auto_promote and not ctx.can("configs.promote"):
        raise HTTPException(403, "Only admins can request automatic promotion")
    run = regression.create_run(db, ctx.org_id, body.dataset_id, cand, base, ctx.user.id, body.auto_promote)
    db.commit()
    return run_out(run)


@router.get("/regression/runs", response_model=list[RunOut])
def list_runs(config_id: int | None = None, limit: int = Query(50, le=200),
              ctx: Ctx = Depends(require("datasets.read")), db: Session = Depends(get_db)):
    q = select(RegressionRun).where(RegressionRun.org_id == ctx.org_id)
    if config_id:
        q = q.where(RegressionRun.candidate_config_id == config_id)
    return [run_out(r) for r in db.scalars(q.order_by(RegressionRun.id.desc()).limit(limit)).all()]


@router.get("/regression/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, ctx: Ctx = Depends(require("datasets.read")), db: Session = Depends(get_db)):
    return run_out(get_owned(db, RegressionRun, run_id, ctx))


@router.post("/configs/{cfg_id}/promote")
def promote_config(cfg_id: int, ctx: Ctx = Depends(require("configs.promote")), db: Session = Depends(get_db)):
    """Promotion is only allowed when the config's latest completed regression run passed the gate."""
    cfg = get_owned(db, EvalConfig, cfg_id, ctx)
    if cfg.status == "production":
        raise HTTPException(409, "Already in production")
    run = regression.latest_gate_for(db, cfg)
    if run is None:
        raise HTTPException(409, {"message": "Run a regression test for this configuration first", "failures": []})
    if not run.gate["passed"]:
        raise HTTPException(409, {"message": f"Blocked by quality gate (regression run #{run.id})",
                                  "failures": run.gate["failures"], "regression_run_id": run.id})
    regression.promote(db, cfg)
    db.commit()
    return {"promoted": True, "regression_run_id": run.id, "config": config_out(cfg)}


# ---------- alerts ----------

class AlertOut(ORM):
    id: int
    kind: str
    severity: str
    message: str
    data: dict
    is_read: bool
    created_at: datetime


@router.get("/alerts", response_model=list[AlertOut])
def list_alerts(unread_only: bool = False, ctx: Ctx = Depends(require("analytics.read")), db: Session = Depends(get_db)):
    q = select(Alert).where(Alert.org_id == ctx.org_id)
    if unread_only:
        q = q.where(Alert.is_read.is_(False))
    return db.scalars(q.order_by(Alert.created_at.desc()).limit(50)).all()


@router.post("/alerts/{alert_id}/read", response_model=AlertOut)
def mark_read(alert_id: int, ctx: Ctx = Depends(require("analytics.read")), db: Session = Depends(get_db)):
    alert = get_owned(db, Alert, alert_id, ctx)
    alert.is_read = True
    db.commit()
    return alert
