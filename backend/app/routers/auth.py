from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import PERMISSIONS, create_token, current_user, verify_password
from app.db import get_db
from app.models import User
from app.routers.schemas import UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.strip().lower()))
    # same message for unknown email and bad password
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    return {"access_token": create_token(user), "token_type": "bearer", "user": UserOut.model_validate(user)}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {
        "user": UserOut.model_validate(user),
        "permissions": sorted(p for p, roles in PERMISSIONS.items() if user.role in roles),
    }
