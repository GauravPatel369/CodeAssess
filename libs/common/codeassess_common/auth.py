"""FastAPI dependencies for identity, roles and internal-only routes.

The monolith loaded the user row on every request. A service cannot do that,
because the users table now belongs to the auth service. So identity comes
from the verified token itself: id, role and display name are claims.

The trade-off is the one stateless auth always makes, now applied everywhere:
deactivating an account takes effect when the 15-minute access token expires,
not instantly. The refresh token *is* checked against the auth database, so a
disabled account cannot get a new one.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from codeassess_common import security
from codeassess_common.config import get_settings
from codeassess_common.enums import UserRole
from codeassess_common.logging import user_id_ctx

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class AuthUser:
    """The caller, as the token describes them."""

    id: uuid.UUID
    role: UserRole
    display_name: str

    @property
    def is_admin(self) -> bool:
        return self.role is UserRole.ADMIN


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "unauthenticated", "message": message},
        headers={"WWW-Authenticate": "Bearer"},
    )


def user_from_token(token: str) -> AuthUser:
    """Verify an access token and build the caller. Raises AuthError."""
    claims = security.decode_token(token, expect="access")
    try:
        role = UserRole(claims.role)
    except ValueError as exc:
        raise security.AuthError("unknown role") from exc
    return AuthUser(id=claims.subject, role=role, display_name=claims.display_name)


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> AuthUser:
    if credentials is None or not credentials.credentials:
        raise _unauthorized("Missing bearer token")
    try:
        user = user_from_token(credentials.credentials)
    except security.AuthError as exc:
        raise _unauthorized(str(exc)) from exc

    user_id_ctx.set(str(user.id))
    request.state.user = user
    return user


CurrentUser = Annotated[AuthUser, Depends(get_current_user)]


def require_role(*roles: UserRole):
    """Role gate. Admin passes every gate, encoded once so no route forgets it."""

    async def _guard(user: CurrentUser) -> AuthUser:
        if user.role is UserRole.ADMIN or user.role in roles:
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "insufficient_role",
                "message": f"Requires one of: {', '.join(r.value for r in roles)}",
            },
        )

    return _guard


RequireAdmin = Annotated[AuthUser, Depends(require_role(UserRole.ADMIN))]
RequireInterviewer = Annotated[AuthUser, Depends(require_role(UserRole.INTERVIEWER))]


async def require_internal(
    x_internal_token: Annotated[str | None, Header(alias="X-Internal-Token")] = None,
) -> None:
    """Gate for /internal/* routes: callable by other services only.

    The gateway refuses /internal paths outright, so this is the second of two
    locks. compare_digest keeps the check constant-time.
    """
    expected = get_settings().internal_service_token.get_secret_value()
    if not x_internal_token or not secrets.compare_digest(x_internal_token, expected):
        # 404, not 401: an outsider should not learn these routes exist.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Not found"},
        )


InternalOnly = Depends(require_internal)


async def get_idempotency_key(
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> str | None:
    """Read and bound the Idempotency-Key header (it becomes part of an index)."""
    if idempotency_key is None:
        return None
    key = idempotency_key.strip()
    if not key:
        return None
    if len(key) > 64:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_idempotency_key", "message": "Key must be <= 64 characters"},
        )
    return key
