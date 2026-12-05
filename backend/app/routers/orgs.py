import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Ctx, current_user, require, require_global
from app.db import get_db
from app.models import DEFAULT_ORG_SETTINGS, Dataset, Organization, Role, User
from app.routers.schemas import OrgOut

router = APIRouter(tags=["organizations"])


class OrgIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    industry: str | None = None


@router.get("/orgs", response_model=list[OrgOut])
def list_orgs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    # super admins see all tenants, everyone else only their own
    q = select(Organization).order_by(Organization.id)
    if user.role != Role.SUPER_ADMIN:
        q = q.where(Organization.id == user.org_id)
    return db.scalars(q).all()


@router.post("/orgs", response_model=OrgOut, status_code=201)
def create_org(body: OrgIn, _: User = Depends(require_global("orgs.manage")), db: Session = Depends(get_db)):
    slug = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")
    if db.scalar(select(Organization).where(Organization.slug == slug)):
        raise HTTPException(409, "Organization with this name already exists")
    org = Organization(name=body.name, slug=slug, industry=body.industry, settings=dict(DEFAULT_ORG_SETTINGS))
    db.add(org)
    db.commit()
    return org


class ScheduleIn(BaseModel):
    dataset_id: int
    interval_hours: int = Field(default=24, ge=1, le=24 * 30)


class SettingsIn(BaseModel):
    gate: dict[str, float] | None = None
    review_sample_rate: float | None = Field(default=None, ge=0, le=1)
    regression_schedule: ScheduleIn | None = None  # send null to switch scheduled regression off


@router.patch("/org/settings", response_model=OrgOut)
def update_settings(body: SettingsIn, ctx: Ctx = Depends(require("settings.write")), db: Session = Depends(get_db)):
    org = db.get(Organization, ctx.org_id)
    settings = {**DEFAULT_ORG_SETTINGS, **(org.settings or {})}
    if body.gate is not None:
        unknown = set(body.gate) - set(DEFAULT_ORG_SETTINGS["gate"])
        if unknown:
            raise HTTPException(422, f"Unknown gate thresholds: {sorted(unknown)}")
        settings["gate"] = {**settings["gate"], **body.gate}
    if body.review_sample_rate is not None:
        settings["review_sample_rate"] = body.review_sample_rate
    if "regression_schedule" in body.model_fields_set:
        if body.regression_schedule and not db.scalar(select(Dataset.id).where(
                Dataset.id == body.regression_schedule.dataset_id, Dataset.org_id == ctx.org_id)):
            raise HTTPException(404, "Dataset not found")
        settings["regression_schedule"] = body.regression_schedule.model_dump() if body.regression_schedule else None
    org.settings = settings  # reassign so SQLAlchemy sees the JSON change
    db.commit()
    return org
