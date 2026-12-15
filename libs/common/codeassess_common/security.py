"""Token verification, used by every service.

Verification only. Minting tokens needs the private key, which only the auth
service holds; a service that can verify cannot forge. See
docs/adr/0012-split-into-microservices.md.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import jwt

from codeassess_common.config import get_settings

TokenType = Literal["access", "refresh"]


class AuthError(Exception):
    """Raised for any credential or token failure."""


@dataclass(frozen=True, slots=True)
class TokenClaims:
    subject: uuid.UUID
    role: str
    display_name: str
    token_type: TokenType
    jti: uuid.UUID
    family_id: uuid.UUID | None
    expires_at: datetime
    issued_at: datetime


def issuer() -> str:
    return get_settings().app_name.lower()


def decode_token(
    token: str, *, expect: TokenType | None = None, key: str | None = None
) -> TokenClaims:
    """Verify a JWT and return its claims, raising AuthError on any problem."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            key or settings.read_public_key(),
            # Pinned, never read from the token header: that is the alg=none
            # and RS/HS confusion class of attack.
            algorithms=[settings.jwt_algorithm],
            issuer=issuer(),
            options={"require": ["exp", "iat", "sub", "type", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError("invalid token") from exc

    token_type = payload.get("type")
    if expect is not None and token_type != expect:
        # Stops a refresh token being replayed as a bearer token.
        raise AuthError(f"expected {expect} token, got {token_type}")

    try:
        subject = uuid.UUID(payload["sub"])
        jti = uuid.UUID(payload["jti"])
    except (KeyError, ValueError) as exc:
        raise AuthError("malformed token claims") from exc

    family_raw = payload.get("fam")
    return TokenClaims(
        subject=subject,
        role=str(payload.get("role", "student")),
        display_name=str(payload.get("name", "")),
        token_type=token_type,  # type: ignore[arg-type]
        jti=jti,
        family_id=uuid.UUID(family_raw) if family_raw else None,
        expires_at=datetime.fromtimestamp(payload["exp"], tz=UTC),
        issued_at=datetime.fromtimestamp(payload["iat"], tz=UTC),
    )
