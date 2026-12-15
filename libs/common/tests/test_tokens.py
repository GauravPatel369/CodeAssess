"""Token verification as every service does it: public key only.

Each test pins a property an attacker would otherwise exploit. The RS256
switch adds one the monolith could not have: algorithm confusion, where an
attacker signs an HS256 token using the PUBLIC key as the HMAC secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from codeassess_common.security import AuthError, decode_token, issuer
from codeassess_common.testing import make_key_pair

PRIVATE, PUBLIC = make_key_pair()


def claims(**override) -> dict:
    now = datetime.now(UTC)
    base = {
        "sub": str(uuid.uuid4()),
        "role": "student",
        "name": "Test User",
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "iss": issuer(),
    }
    base.update(override)
    return {k: v for k, v in base.items() if v is not None}


def sign(payload: dict, key: str = PRIVATE, alg: str = "RS256") -> str:
    return jwt.encode(payload, key, algorithm=alg)


def test_a_token_signed_by_the_auth_service_verifies() -> None:
    payload = claims(role="admin")
    decoded = decode_token(sign(payload), expect="access")
    assert str(decoded.subject) == payload["sub"]
    assert decoded.role == "admin"
    assert decoded.display_name == "Test User"


def test_rs_hs_confusion_is_rejected() -> None:
    """Sign HS256 with the PUBLIC key as the secret, which anyone can read.

    A verifier that took the algorithm from the token header would accept
    this. The algorithm is pinned to RS256, so it must not. Built by hand
    because PyJWT itself refuses to use a PEM key as an HMAC secret.
    """

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    header = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64(json.dumps(claims(role="admin")).encode())
    signature = hmac.new(PUBLIC.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
    forged = f"{header}.{body}.{b64(signature)}"
    with pytest.raises(AuthError):
        decode_token(forged)


def test_alg_none_is_rejected() -> None:
    unsigned = jwt.encode(claims(role="admin"), key="", algorithm="none")
    with pytest.raises(AuthError):
        decode_token(unsigned)


def test_a_token_signed_with_another_key_is_rejected() -> None:
    other_private, _ = make_key_pair.__wrapped__()
    with pytest.raises(AuthError):
        decode_token(sign(claims(), key=other_private))


def test_expired_token_is_rejected() -> None:
    past = datetime.now(UTC) - timedelta(hours=1)
    token = sign(claims(iat=int(past.timestamp()) - 60, exp=int(past.timestamp())))
    with pytest.raises(AuthError, match="expired"):
        decode_token(token)


def test_token_from_another_issuer_is_rejected() -> None:
    with pytest.raises(AuthError):
        decode_token(sign(claims(iss="someone-else")))


@pytest.mark.parametrize("missing", ["sub", "type", "jti", "exp"])
def test_token_missing_a_required_claim_is_rejected(missing: str) -> None:
    with pytest.raises(AuthError):
        decode_token(sign(claims(**{missing: None})))


def test_refresh_token_is_refused_where_access_is_required() -> None:
    """Otherwise a stolen refresh token is a 14-day bearer credential."""
    with pytest.raises(AuthError, match="expected access"):
        decode_token(sign(claims(type="refresh", fam=str(uuid.uuid4()))), expect="access")
