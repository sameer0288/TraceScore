from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Ctx, get_owned, hash_password, require
from app.db import get_db
from app.models import Role, User
from app.routers.schemas import UserOut

router = APIRouter(prefix="/users", tags=["users"])

TENANT_ROLES = [r for r in Role.ALL if r != Role.SUPER_ADMIN]


class UserIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field(min_length=2)
    role: str
    password: str = Field(min_length=8)


class UserPatch(BaseModel):
    name: str | None = None
    role: str | None = None
    is_active: bool | None = None


@router.get("", response_model=list[UserOut])
def list_users(role: str | None = None, ctx: Ctx = Depends(require("users.read")), db: Session = Depends(get_db)):
    q = select(User).where(User.org_id == ctx.org_id).order_by(User.role, User.name)
    if ctx.is_agent:  # agents only see themselves
        q = q.where(User.id == ctx.user.id)
    if role:
        q = q.where(User.role == role)
    return db.scalars(q).all()


@router.post("", response_model=UserOut, status_code=201)
def create_user(body: UserIn, ctx: Ctx = Depends(require("users.manage")), db: Session = Depends(get_db)):
    if body.role not in TENANT_ROLES:
        raise HTTPException(422, f"role must be one of {TENANT_ROLES}")
    if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
        raise HTTPException(409, "Email already registered")
    user = User(org_id=ctx.org_id, email=body.email.lower(), name=body.name, role=body.role,
                password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserPatch, ctx: Ctx = Depends(require("users.manage")), db: Session = Depends(get_db)):
    user = get_owned(db, User, user_id, ctx)
    if user.id == ctx.user.id and (body.role or body.is_active is False):
        raise HTTPException(400, "You cannot change your own role or deactivate yourself")
    if body.role is not None:
        if body.role not in TENANT_ROLES:
            raise HTTPException(422, f"role must be one of {TENANT_ROLES}")
        user.role = body.role
    if body.name is not None:
        user.name = body.name
    if body.is_active is not None:
        user.is_active = body.is_active
    db.commit()
    return user
