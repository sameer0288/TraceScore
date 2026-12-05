"""Versioned evaluation criteria, evaluation prompts and model configurations.

Lifecycle for criteria and prompts: draft -> published -> archived.
Drafts are editable; published versions are frozen (edit = create the next version).
Model configurations may only reference published versions.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Ctx, get_owned, require
from app.db import get_db
from app.llm.catalog import MODELS
from app.llm.prompts import REQUIRED_PLACEHOLDERS
from app.models import CriteriaVersion, EvalConfig, PromptVersion, VersionStatus, utcnow
from app.routers.schemas import ORM

router = APIRouter(tags=["versioning"])


# ---------- shared helpers ----------

def next_version(db: Session, model, org_id: int, name: str) -> int:
    return (db.scalar(select(func.max(model.version)).where(model.org_id == org_id, model.name == name)) or 0) + 1


def ensure_draft(obj) -> None:
    if obj.status != VersionStatus.DRAFT:
        raise HTTPException(409, f"Version {obj.version} is {obj.status} and immutable. Create a new version instead.")


def publish(obj) -> None:
    ensure_draft(obj)
    obj.status = VersionStatus.PUBLISHED
    obj.published_at = utcnow()


# ---------- criteria ----------

class Criterion(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=5, max_length=600)
    weight: float = Field(gt=0, le=100)
    pass_threshold: float = Field(default=50, ge=0, le=100)
    mandatory: bool = False


class CriteriaIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = None
    criteria: list[Criterion] = Field(min_length=1, max_length=15)
    overall_pass_threshold: float = Field(default=70, ge=0, le=100)

    @field_validator("criteria")
    @classmethod
    def unique_keys(cls, v: list[Criterion]):
        keys = [c.key for c in v]
        if len(keys) != len(set(keys)):
            raise ValueError("criterion keys must be unique")
        return v


class CriteriaOut(ORM):
    id: int
    name: str
    version: int
    description: str | None
    criteria: list[dict]
    overall_pass_threshold: float
    status: str
    created_at: datetime
    published_at: datetime | None


@router.get("/criteria", response_model=list[CriteriaOut])
def list_criteria(ctx: Ctx = Depends(require("criteria.read")), db: Session = Depends(get_db)):
    return db.scalars(select(CriteriaVersion).where(CriteriaVersion.org_id == ctx.org_id)
                      .order_by(CriteriaVersion.name, CriteriaVersion.version.desc())).all()


@router.get("/criteria/{cid}", response_model=CriteriaOut)
def get_criteria(cid: int, ctx: Ctx = Depends(require("criteria.read")), db: Session = Depends(get_db)):
    return get_owned(db, CriteriaVersion, cid, ctx)


@router.post("/criteria", response_model=CriteriaOut, status_code=201)
def create_criteria(body: CriteriaIn, ctx: Ctx = Depends(require("criteria.write")), db: Session = Depends(get_db)):
    cv = CriteriaVersion(org_id=ctx.org_id, name=body.name, version=next_version(db, CriteriaVersion, ctx.org_id, body.name),
                         description=body.description, criteria=[c.model_dump() for c in body.criteria],
                         overall_pass_threshold=body.overall_pass_threshold, created_by=ctx.user.id)
    db.add(cv)
    db.commit()
    return cv


@router.put("/criteria/{cid}", response_model=CriteriaOut)
def update_criteria(cid: int, body: CriteriaIn, ctx: Ctx = Depends(require("criteria.write")), db: Session = Depends(get_db)):
    cv = get_owned(db, CriteriaVersion, cid, ctx)
    ensure_draft(cv)
    if body.name != cv.name:
        raise HTTPException(422, "Name is fixed for a version family")
    cv.description, cv.overall_pass_threshold = body.description, body.overall_pass_threshold
    cv.criteria = [c.model_dump() for c in body.criteria]
    db.commit()
    return cv


@router.post("/criteria/{cid}/new-version", response_model=CriteriaOut, status_code=201)
def fork_criteria(cid: int, ctx: Ctx = Depends(require("criteria.write")), db: Session = Depends(get_db)):
    src = get_owned(db, CriteriaVersion, cid, ctx)
    cv = CriteriaVersion(org_id=ctx.org_id, name=src.name, version=next_version(db, CriteriaVersion, ctx.org_id, src.name),
                         description=src.description, criteria=list(src.criteria),
                         overall_pass_threshold=src.overall_pass_threshold, created_by=ctx.user.id)
    db.add(cv)
    db.commit()
    return cv


@router.post("/criteria/{cid}/publish", response_model=CriteriaOut)
def publish_criteria(cid: int, ctx: Ctx = Depends(require("criteria.write")), db: Session = Depends(get_db)):
    cv = get_owned(db, CriteriaVersion, cid, ctx)
    publish(cv)
    db.commit()
    return cv


@router.post("/criteria/{cid}/archive", response_model=CriteriaOut)
def archive_criteria(cid: int, ctx: Ctx = Depends(require("criteria.write")), db: Session = Depends(get_db)):
    cv = get_owned(db, CriteriaVersion, cid, ctx)
    cv.status = VersionStatus.ARCHIVED
    db.commit()
    return cv


# ---------- prompts ----------

class PromptIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    system_prompt: str = Field(min_length=20, max_length=20_000)
    user_template: str = Field(min_length=20, max_length=20_000)
    notes: str | None = None

    @model_validator(mode="after")
    def has_placeholders(self):
        missing = [p for p in REQUIRED_PLACEHOLDERS if p not in self.user_template]
        if missing:
            raise ValueError(f"user_template is missing placeholders: {missing}")
        return self


class PromptOut(ORM):
    id: int
    name: str
    version: int
    system_prompt: str
    user_template: str
    notes: str | None
    status: str
    created_at: datetime
    published_at: datetime | None


@router.get("/prompts", response_model=list[PromptOut])
def list_prompts(ctx: Ctx = Depends(require("prompts.read")), db: Session = Depends(get_db)):
    return db.scalars(select(PromptVersion).where(PromptVersion.org_id == ctx.org_id)
                      .order_by(PromptVersion.name, PromptVersion.version.desc())).all()


@router.get("/prompts/{pid}", response_model=PromptOut)
def get_prompt(pid: int, ctx: Ctx = Depends(require("prompts.read")), db: Session = Depends(get_db)):
    return get_owned(db, PromptVersion, pid, ctx)


@router.post("/prompts", response_model=PromptOut, status_code=201)
def create_prompt(body: PromptIn, ctx: Ctx = Depends(require("prompts.write")), db: Session = Depends(get_db)):
    pv = PromptVersion(org_id=ctx.org_id, version=next_version(db, PromptVersion, ctx.org_id, body.name),
                       created_by=ctx.user.id, **body.model_dump())
    db.add(pv)
    db.commit()
    return pv


@router.put("/prompts/{pid}", response_model=PromptOut)
def update_prompt(pid: int, body: PromptIn, ctx: Ctx = Depends(require("prompts.write")), db: Session = Depends(get_db)):
    pv = get_owned(db, PromptVersion, pid, ctx)
    ensure_draft(pv)
    if body.name != pv.name:
        raise HTTPException(422, "Name is fixed for a version family")
    pv.system_prompt, pv.user_template, pv.notes = body.system_prompt, body.user_template, body.notes
    db.commit()
    return pv


@router.post("/prompts/{pid}/new-version", response_model=PromptOut, status_code=201)
def fork_prompt(pid: int, ctx: Ctx = Depends(require("prompts.write")), db: Session = Depends(get_db)):
    src = get_owned(db, PromptVersion, pid, ctx)
    pv = PromptVersion(org_id=ctx.org_id, name=src.name, version=next_version(db, PromptVersion, ctx.org_id, src.name),
                       system_prompt=src.system_prompt, user_template=src.user_template,
                       notes=f"copied from v{src.version}", created_by=ctx.user.id)
    db.add(pv)
    db.commit()
    return pv


@router.post("/prompts/{pid}/publish", response_model=PromptOut)
def publish_prompt(pid: int, ctx: Ctx = Depends(require("prompts.write")), db: Session = Depends(get_db)):
    pv = get_owned(db, PromptVersion, pid, ctx)
    publish(pv)
    db.commit()
    return pv


@router.post("/prompts/{pid}/archive", response_model=PromptOut)
def archive_prompt(pid: int, ctx: Ctx = Depends(require("prompts.write")), db: Session = Depends(get_db)):
    pv = get_owned(db, PromptVersion, pid, ctx)
    pv.status = VersionStatus.ARCHIVED
    db.commit()
    return pv


# ---------- model configurations ----------

class ConfigIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    model: str
    fallback_model: str | None = None
    effort: str | None = Field(default=None, pattern="^(low|medium|high)$")
    prompt_version_id: int
    criteria_version_id: int

    @field_validator("model", "fallback_model")
    @classmethod
    def known_model(cls, v):
        if v is not None and v not in MODELS:
            raise ValueError(f"unknown model '{v}'. Known: {sorted(MODELS)}")
        return v


class ConfigOut(ORM):
    id: int
    name: str
    provider: str
    model: str
    fallback_model: str | None
    effort: str | None
    prompt_version_id: int
    criteria_version_id: int
    status: str
    created_at: datetime
    promoted_at: datetime | None
    prompt_label: str | None = None
    criteria_label: str | None = None


def config_out(c: EvalConfig) -> ConfigOut:
    return ConfigOut.model_validate(c).model_copy(update={
        "prompt_label": f"{c.prompt_version.name} v{c.prompt_version.version}",
        "criteria_label": f"{c.criteria_version.name} v{c.criteria_version.version}",
    })


@router.get("/models")
def list_models(_: Ctx = Depends(require("configs.read"))):
    return [m.__dict__ for m in MODELS.values()]


@router.get("/configs", response_model=list[ConfigOut])
def list_configs(ctx: Ctx = Depends(require("configs.read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(EvalConfig).where(EvalConfig.org_id == ctx.org_id).order_by(EvalConfig.id)).all()
    return [config_out(c) for c in rows]


@router.post("/configs", response_model=ConfigOut, status_code=201)
def create_config(body: ConfigIn, ctx: Ctx = Depends(require("configs.write")), db: Session = Depends(get_db)):
    pv = get_owned(db, PromptVersion, body.prompt_version_id, ctx)
    cv = get_owned(db, CriteriaVersion, body.criteria_version_id, ctx)
    if pv.status != VersionStatus.PUBLISHED or cv.status != VersionStatus.PUBLISHED:
        raise HTTPException(409, "Model configurations can only use published prompt and criteria versions")
    if body.fallback_model and MODELS[body.fallback_model].provider != MODELS[body.model].provider:
        raise HTTPException(422, "Fallback model must use the same provider")
    cfg = EvalConfig(org_id=ctx.org_id, provider=MODELS[body.model].provider, created_by=ctx.user.id, **body.model_dump())
    db.add(cfg)
    db.commit()
    return config_out(cfg)


@router.post("/configs/{cfg_id}/retire", response_model=ConfigOut)
def retire_config(cfg_id: int, ctx: Ctx = Depends(require("configs.write")), db: Session = Depends(get_db)):
    cfg = get_owned(db, EvalConfig, cfg_id, ctx)
    if cfg.status == "production":
        raise HTTPException(409, "Promote another configuration before retiring the production one")
    cfg.status = "retired"
    db.commit()
    return config_out(cfg)
