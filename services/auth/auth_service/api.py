from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from auth_service import service as auth_service
from auth_service.db import DbSession
from auth_service.models import User
from auth_service.schemas import (
    AuthResponse,
    RefreshRequest,
    SignInRequest,
    SignUpRequest,
    TokenPair,
    UserOut,
)
from codeassess_common.auth import CurrentUser, InternalOnly

router = APIRouter(prefix="/auth", tags=["auth"])
internal = APIRouter(prefix="/internal", tags=["internal"], dependencies=[InternalOnly])


def _client(request: Request) -> tuple[str | None, str | None]:
    """Best-effort client fingerprint for the session record, never for authz.

    The gateway sets X-Forwarded-For; it is only trustworthy because nothing
    reaches this service except through the gateway.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = (
        forwarded.split(",")[0].strip()
        if forwarded
        else (request.client.host if request.client else None)
    )
    return request.headers.get("user-agent"), ip


@router.post(
    "/signup",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account",
)
async def sign_up(payload: SignUpRequest, request: Request, db: DbSession) -> AuthResponse:
    ua, ip = _client(request)
    return await auth_service.sign_up(
        db,
        email=payload.email,
        display_name=payload.display_name,
        password=payload.password,
        user_agent=ua,
        ip=ip,
    )


@router.post("/signin", response_model=AuthResponse, summary="Sign in")
async def sign_in(payload: SignInRequest, request: Request, db: DbSession) -> AuthResponse:
    ua, ip = _client(request)
    return await auth_service.sign_in(
        db, email=payload.email, password=payload.password, user_agent=ua, ip=ip
    )


@router.post(
    "/refresh",
    response_model=TokenPair,
    summary="Rotate an access token",
    description=(
        "Exchanges a refresh token for a new pair. The presented token is revoked. "
        "Replaying a revoked token revokes the entire family and forces a fresh sign-in."
    ),
)
async def refresh(payload: RefreshRequest, request: Request, db: DbSession) -> TokenPair:
    ua, ip = _client(request)
    return await auth_service.refresh(db, refresh_token=payload.refresh_token, user_agent=ua, ip=ip)


@router.post("/signout", status_code=status.HTTP_204_NO_CONTENT, summary="End this session")
async def sign_out(payload: RefreshRequest, db: DbSession) -> Response:
    await auth_service.sign_out(db, refresh_token=payload.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/signout-all",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="End every session for this account",
)
async def sign_out_all(user: CurrentUser, db: DbSession) -> Response:
    await auth_service.sign_out_everywhere(db, user_id=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut, summary="Current user")
async def me(user: CurrentUser, db: DbSession) -> UserOut:
    row = await db.get(User, user.id)
    if row is None or not row.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "unauthenticated", "message": "Account no longer exists"},
        )
    return UserOut.model_validate(row)


# ----------------------------------------------------------------- internal ---


class UserBrief(BaseModel):
    id: uuid.UUID
    display_name: str
    role: str
    is_active: bool


class UserBatch(BaseModel):
    ids: list[uuid.UUID]


@internal.post("/users/batch", response_model=list[UserBrief])
async def users_batch(body: UserBatch, db: DbSession) -> list[UserBrief]:
    """Display names for a set of users, e.g. room participants who are offline."""
    if not body.ids:
        return []
    rows = (await db.execute(select(User).where(User.id.in_(body.ids[:200])))).scalars().all()
    return [
        UserBrief(id=u.id, display_name=u.display_name, role=u.role.value, is_active=u.is_active)
        for u in rows
    ]
