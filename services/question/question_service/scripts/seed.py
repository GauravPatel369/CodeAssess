"""Seed the question bank.

Idempotent: re-running updates existing rows rather than duplicating them.

    python -m question_service.scripts.seed
    python -m question_service.scripts.seed --reset     # delete all questions first

Questions are attributed to the demo admin by a deterministic id
(``demo_user_id``), so this needs no call to the auth service.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import delete, select

from codeassess_common.demo import DEMO_ADMIN_EMAIL, demo_user_id
from codeassess_common.enums import Difficulty, QuestionType
from codeassess_common.logging import configure_logging, get_logger
from question_service.db import db as database
from question_service.models import ProcessedEvent, Question, TestCase
from question_service.scripts.seed_data import QUESTIONS

log = get_logger(__name__)


def seed_questions(db) -> tuple[int, int]:
    author_id = demo_user_id(DEMO_ADMIN_EMAIL)
    created = updated = 0
    for spec in QUESTIONS:
        question = db.execute(
            select(Question).where(Question.slug == spec["slug"])
        ).scalar_one_or_none()

        if question is None:
            question = Question(slug=spec["slug"])
            db.add(question)
            created += 1
        else:
            # Replace test cases wholesale so an edited seed does not leave
            # stale cases behind and silently change a question's scoring.
            question.test_cases.clear()
            db.flush()
            updated += 1

        question.title = spec["title"]
        question.prompt = spec["prompt"]
        question.constraints_md = spec.get("constraints_md", "")
        question.type = QuestionType(spec["type"])
        question.difficulty = Difficulty(spec["difficulty"])
        question.topic = spec["topic"]
        question.tags = spec.get("tags", [])
        question.time_limit_ms = spec.get("time_limit_ms", 5000)
        question.memory_limit_mb = spec.get("memory_limit_mb", 256)
        question.allowed_languages = spec.get("allowed_languages", [])
        question.starter_code = spec.get("starter_code", {})
        question.reference_solution = spec.get("reference_solution")
        question.payload = spec.get("payload", {})
        question.created_by_id = author_id
        question.is_active = True

        for ordinal, case in enumerate(spec.get("test_cases", [])):
            question.test_cases.append(
                TestCase(
                    ordinal=ordinal,
                    stdin=case.get("stdin", ""),
                    expected_stdout=case["expected_stdout"],
                    is_sample=case.get("is_sample", False),
                    weight=case.get("weight", 1.0),
                    explanation=case.get("explanation", ""),
                )
            )
    db.flush()
    return created, updated


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the question bank")
    parser.add_argument("--reset", action="store_true", help="delete all questions first")
    args = parser.parse_args()

    configure_logging()

    with database.sync_scope() as db:
        if args.reset:
            for model in (TestCase, Question, ProcessedEvent):
                db.execute(delete(model))
            log.info("seed.reset_complete")
        created, updated = seed_questions(db)

    print(f"question-service seed: {created} created, {updated} updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
