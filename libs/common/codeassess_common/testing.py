"""Test support shared by every service's test suite.

Call ``prepare_test_env()`` at the top of a ``conftest.py``, before anything
imports a service's config: settings are read once, at import.
"""

from __future__ import annotations

import os
from functools import lru_cache


@lru_cache(maxsize=1)
def make_key_pair() -> tuple[str, str]:
    """A throwaway RSA key pair, generated once per test process."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private, public


def prepare_test_env(**extra: str) -> None:
    private, public = make_key_pair()
    os.environ.setdefault("ENVIRONMENT", "test")
    os.environ.setdefault("LOG_LEVEL", "CRITICAL")
    os.environ.setdefault("LOG_JSON", "false")
    os.environ["JWT_PUBLIC_KEY"] = public
    os.environ["JWT_PRIVATE_KEY"] = private
    for name, value in extra.items():
        os.environ.setdefault(name, value)
