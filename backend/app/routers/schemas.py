"""Response schemas shared by several routers."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserOut(ORM):
    id: int
    org_id: int | None
    email: str
    name: str
    role: str
    is_active: bool


class OrgOut(ORM):
    id: int
    name: str
    slug: str
    industry: str | None
    settings: dict
    created_at: datetime
