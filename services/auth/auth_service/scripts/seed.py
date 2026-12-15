"""Seed the demo accounts.

Idempotent. Demo users get deterministic ids (``demo_user_id``) so the other
services' seeds can refer to them without calling this service.

    python -m auth_service.scripts.seed
    python -m auth_service.scripts.seed --reset     # delete all accounts first
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import delete, select

from auth_service.db import db as database
from auth_service.models import ProcessedEvent, RefreshToken, User
from auth_service.security import hash_password
from codeassess_common.demo import demo_user_id
from codeassess_common.enums import UserRole
from codeassess_common.logging import configure_logging, get_logger

log = get_logger(__name__)

DEMO_USERS = [
    ("admin@codeassess.dev", "Platform Admin", UserRole.ADMIN, "admin-password-123"),
    ("interviewer@codeassess.dev", "Sam Interviewer", UserRole.INTERVIEWER, "interviewer-pass-123"),
    ("student@codeassess.dev", "Alex Candidate", UserRole.STUDENT, "student-password-123"),
]


def seed_users(db) -> int:
    for email, name, role, password in DEMO_USERS:
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            user = User(id=demo_user_id(email), email=email)
            db.add(user)
        user.display_name = name
        user.role = role
        user.password_hash = hash_password(password)
    db.flush()
    return len(DEMO_USERS)


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the demo accounts")
    parser.add_argument("--reset", action="store_true", help="delete all accounts first")
    args = parser.parse_args()

    configure_logging()

    with database.sync_scope() as db:
        if args.reset:
            for model in (RefreshToken, ProcessedEvent, User):
                db.execute(delete(model))
            log.info("seed.reset_complete")
        count = seed_users(db)

    print(f"auth-service seed: {count} demo accounts")
    print("  Sign in with:")
    for email, _, role, password in DEMO_USERS:
        print(f"    {role.value:12s} {email:28s} {password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
