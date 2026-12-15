"""Auth primitives: passwords and token issuing.

Each test pins a property an attacker would otherwise exploit. Token
verification itself is shared by every service and is tested in
libs/common/tests/test_tokens.py; this covers what only the auth service does.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

import pytest
from auth_service import security
from auth_service.config import AuthSettings

from codeassess_common.auth import user_from_token
from codeassess_common.enums import UserRole

# ------------------------------------------------------------- passwords ---


def test_hash_is_argon2id_and_salted() -> None:
    h1 = security.hash_password("hunter2hunter2")
    h2 = security.hash_password("hunter2hunter2")
    assert h1.startswith("$argon2id$")
    assert h1 != h2


def test_verify_accepts_the_right_password_and_rejects_others() -> None:
    h = security.hash_password("correct horse battery staple")
    assert security.verify_password("correct horse battery staple", h)[0] is True
    assert security.verify_password("Correct horse battery staple", h)[0] is False
    assert security.verify_password("", h)[0] is False


def test_verify_does_not_raise_on_a_corrupt_stored_hash() -> None:
    ok, _ = security.verify_password("anything", "not-a-hash")
    assert ok is False


def test_long_passwords_are_not_truncated() -> None:
    """bcrypt silently ignores everything past 72 bytes; argon2 must not."""
    base = "x" * 72
    h = security.hash_password(base + "A" * 28)
    assert security.verify_password(base + "B" * 28, h)[0] is False


def test_dummy_verify_costs_roughly_a_real_verify() -> None:
    """Equalises timing so a wrong email and a wrong password look the same."""
    h = security.hash_password("some password here")
    start = time.perf_counter()
    security.verify_password("wrong password here", h)
    real = time.perf_counter() - start
    start = time.perf_counter()
    security.dummy_verify()
    dummy = time.perf_counter() - start
    assert 0.2 < (dummy / real) < 5.0, f"real={real:.4f}s dummy={dummy:.4f}s"


# ---------------------------------------------------------------- tokens ---


def test_access_token_carries_what_other_services_need() -> None:
    """Other services build the caller from the token alone, with no lookup."""
    uid = uuid.uuid4()
    token, expires = security.create_access_token(
        user_id=uid, role="interviewer", display_name="Sam"
    )
    user = user_from_token(token)
    assert user.id == uid
    assert user.role is UserRole.INTERVIEWER
    assert user.display_name == "Sam"
    assert expires > datetime.now(UTC)


def test_tokens_are_rs256_with_a_key_id() -> None:
    import jwt

    token, _ = security.create_access_token(user_id=uuid.uuid4(), role="student")
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "RS256"
    assert header["kid"]


def test_refresh_token_carries_a_family_id() -> None:
    token, _, family = security.create_refresh_token(user_id=uuid.uuid4(), role="student")
    assert security.decode_token(token, expect="refresh").family_id == family


def test_refresh_token_is_not_a_bearer_token() -> None:
    token, _, _ = security.create_refresh_token(user_id=uuid.uuid4(), role="student")
    with pytest.raises(security.AuthError, match="expected access"):
        user_from_token(token)


def test_refresh_tokens_are_stored_only_as_hashes() -> None:
    token, _, _ = security.create_refresh_token(user_id=uuid.uuid4(), role="student")
    digest = security.hash_token(token)
    assert len(digest) == 64
    assert token not in digest
    assert security.hash_token(token) == digest


# ---------------------------------------------------------------- config ---


@pytest.mark.parametrize("token", ["dev-only-internal-token-do-not-ship-0123456789", "short", ""])
def test_production_refuses_a_weak_internal_token(token: str) -> None:
    with pytest.raises(ValueError):
        AuthSettings(environment="production", internal_service_token=token)


def test_production_accepts_a_strong_internal_token() -> None:
    settings = AuthSettings(environment="production", internal_service_token="k" * 48)
    assert settings.environment == "production"
