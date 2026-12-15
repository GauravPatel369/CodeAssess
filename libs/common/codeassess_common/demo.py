"""Deterministic ids for the demo accounts.

Seeding runs per service, against separate databases. The question seed needs
the admin's id as ``created_by_id`` without calling the auth service, so demo
users get ids derived from their email rather than random ones.
"""

from __future__ import annotations

import uuid

_NAMESPACE = uuid.UUID("6f1c2a52-3c1e-4f5b-9a57-0c0dea55e55e")

DEMO_ADMIN_EMAIL = "admin@codeassess.dev"


def demo_user_id(email: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, email.lower())
