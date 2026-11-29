"""Authentication: register (creates an org + admin user) and login."""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.ratelimit import auth_rate_limit
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Organization, User

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterBody(BaseModel):
    email: EmailStr
    password: str
    name: str = ""
    org_name: str | None = None


class LoginBody(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeOut(BaseModel):
    id: str
    email: str
    name: str
    role: str
    org_id: str | None = None


@router.post("/register", response_model=TokenOut, dependencies=[Depends(auth_rate_limit)])
async def register(body: RegisterBody, db: AsyncSession = Depends(get_db)) -> TokenOut:
    if not settings.allow_registration:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Registration is disabled")
    if len(body.password) < settings.password_min_length:
        raise HTTPException(422,
                            f"Password must be at least {settings.password_min_length} characters")
    existing = (await db.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    org = Organization(name=body.org_name or f"{body.name or body.email}'s org")
    db.add(org)
    await db.flush()
    user = User(email=body.email, hashed_password=hash_password(body.password),
                name=body.name, role="admin", org_id=org.id)   # first user of an org is admin
    db.add(user)
    await db.commit()
    return TokenOut(access_token=create_access_token(user.id))


@router.post("/login", response_model=TokenOut, dependencies=[Depends(auth_rate_limit)])
async def login(body: LoginBody, db: AsyncSession = Depends(get_db)) -> TokenOut:
    user = (await db.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.hashed_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    return TokenOut(access_token=create_access_token(user.id))


@router.get("/me", response_model=MeOut)
async def me(user: User = Depends(get_current_user)) -> MeOut:
    return MeOut(id=user.id, email=user.email, name=user.name, role=user.role, org_id=user.org_id)
