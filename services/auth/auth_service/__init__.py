"""Auth service: accounts, sign-in and token rotation.

Owns ``users`` and ``refresh_tokens``. The only service holding the JWT
private key, so the only one that can mint a token; every other service
verifies with the public key.
"""
