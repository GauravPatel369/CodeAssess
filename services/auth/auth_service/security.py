"""Password hashing and token minting. Verification lives in codeassess_common.

Threat model notes that drove these choices are in docs/05-security.md.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from argon2.low_level import Type

from auth_service.config import settings
from codeassess_common.security import AuthError, TokenClaims, decode_token, issuer

__all__ = [
    "AuthError",
    "TokenClaims",
    "create_access_token",
    "create_refresh_token",
    "decode_token",
    "dummy_verify",
    "hash_password",
    "hash_token",
    "verify_password",
]

# Argon2id, not bcrypt: bcrypt silently truncates at 72 bytes and is
# memory-light, which is what GPU cracking rigs want. ~50-100 ms per hash.
_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=64 * 1024,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


# --------------------------------------------------------------- passwords ---


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> tuple[bool, str | None]:
    """Returns ``(ok, new_hash)``; ``new_hash`` is set when a rehash is due."""
    try:
        _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False, None
    except Exception:
        return False, None
    if _hasher.check_needs_rehash(password_hash):
        return True, _hasher.hash(password)
    return True, None


def dummy_verify() -> None:
    """Burn a real verify's worth of CPU for a non-existent account.

    Otherwise "no such user" answers in microseconds and a wrong password in
    ~80 ms, and response time enumerates valid emails.
    """
    _hasher.verify(
        _hasher.hash("timing-equalisation-placeholder"),
        "timing-equalisation-placeholder",
    )


# ------------------------------------------------------------------ tokens ---


def _now() -> datetime:
    return datetime.now(UTC)


def _sign(payload: dict[str, Any]) -> str:
    return jwt.encode(
        payload,
        settings.read_private_key(),
        algorithm=settings.jwt_algorithm,
        headers={"kid": settings.jwt_key_id},
    )


def create_access_token(
    *, user_id: uuid.UUID, role: str, display_name: str = "", extra: dict[str, Any] | None = None
) -> tuple[str, datetime]:
    """Short-lived bearer token, verified by every service without a lookup.

    Carries id, role and display name, because those are what other services
    used to load from the users table they can no longer see.
    """
    issued = _now()
    expires = issued + timedelta(minutes=settings.access_token_ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "name": display_name,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "iss": issuer(),
    }
    if extra:
        payload.update(extra)
    return _sign(payload), expires


def create_refresh_token(
    *, user_id: uuid.UUID, role: str, family_id: uuid.UUID | None = None
) -> tuple[str, datetime, uuid.UUID]:
    """Long-lived rotating token. Returns ``(token, expires_at, family_id)``."""
    issued = _now()
    expires = issued + timedelta(days=settings.refresh_token_ttl_days)
    family = family_id or uuid.uuid4()
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "fam": str(family),
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "iss": issuer(),
    }
    return _sign(payload), expires, family


def hash_token(token: str) -> str:
    """SHA-256, not Argon2: the input is 300+ bits of our own entropy."""
    return hashlib.sha256(token.encode()).hexdigest()
