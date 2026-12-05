"""Authentication, role permissions and the per-request org context.

Isolation rule: every tenant query is filtered by `ctx.org_id`. Records from another org
are reported as 404 (not 403) so ids from other tenants cannot even be probed.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TypeVar

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Organization, Role, User

SA, OA, QM, RV, AG = Role.SUPER_ADMIN, Role.ORG_ADMIN, Role.QUALITY_MANAGER, Role.REVIEWER, Role.SUPPORT_AGENT

# permission -> roles allowed. Enforced on every route via require().
PERMISSIONS: dict[str, set[str]] = {
    "orgs.manage": {SA},
    "users.read": {SA, OA, QM, RV, AG},  # agents only see themselves
    "users.manage": {SA, OA},
    "settings.write": {SA, OA},
    "kb.read": {SA, OA, QM, RV},
    "kb.write": {SA, OA},
    "conversations.read": {SA, OA, QM, RV, AG},  # agents only see their own
    "conversations.write": {SA, OA, QM},
    "criteria.read": {SA, OA, QM, RV},
    "criteria.write": {SA, OA},
    "prompts.read": {SA, OA, QM, RV},
    "prompts.write": {SA, OA},
    "configs.read": {SA, OA, QM, RV},
    "configs.write": {SA, OA},
    "configs.promote": {SA, OA},
    "evaluations.read": {SA, OA, QM, RV, AG},  # agents only see their own
    "evaluations.run": {SA, OA, QM},
    "reviews.write": {SA, OA, QM, RV},
    "playground.run": {SA, OA, QM, RV},
    "datasets.read": {SA, OA, QM, RV},
    "datasets.write": {SA, OA, QM, RV},
    "regression.run": {SA, OA, QM},
    "jobs.manage": {SA, OA, QM},
    "observability.read": {SA, OA, QM},
    "analytics.read": {SA, OA, QM, RV},
    "dashboard.read": {SA, OA, QM, RV, AG},
}

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=10)).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


def create_token(user: User) -> str:
    s = get_settings()
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=s.jwt_expire_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


@dataclass
class Ctx:
    user: User
    org_id: int

    @property
    def role(self) -> str:
        return self.user.role

    @property
    def is_agent(self) -> bool:
        return self.user.role == AG

    def can(self, perm: str) -> bool:
        return self.user.role in PERMISSIONS[perm]


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User:
    if not creds:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User disabled")
    return user


def current_ctx(
    user: User = Depends(current_user),
    x_org_id: int | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Ctx:
    """Resolve the tenant for this request. Members are locked to their own org;
    super admins must pick one explicitly with the X-Org-Id header."""
    if user.role == SA:
        if x_org_id is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Super admin must select an organization (X-Org-Id)")
        if not db.get(Organization, x_org_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
        return Ctx(user=user, org_id=x_org_id)
    if x_org_id is not None and x_org_id != user.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot access another organization")
    return Ctx(user=user, org_id=user.org_id)


def require(perm: str):
    if perm not in PERMISSIONS:
        raise ValueError(f"unknown permission {perm}")

    def dep(ctx: Ctx = Depends(current_ctx)) -> Ctx:
        if not ctx.can(perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Role '{ctx.role}' lacks permission '{perm}'")
        return ctx

    return dep


def require_global(perm: str):
    """For non-tenant routes (e.g. managing organizations)."""

    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in PERMISSIONS[perm]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Role '{user.role}' lacks permission '{perm}'")
        return user

    return dep


M = TypeVar("M")


def get_owned(db: Session, model: type[M], obj_id: int, ctx: Ctx) -> M:
    """Fetch a tenant row by id, 404 if it belongs to another org."""
    obj = db.scalar(select(model).where(model.id == obj_id, model.org_id == ctx.org_id))
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{model.__name__} not found")
    return obj
