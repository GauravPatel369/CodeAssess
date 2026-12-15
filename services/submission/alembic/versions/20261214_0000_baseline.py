"""Baseline schema for the submission service.

Frozen SQL, generated once from the models when the monolith was split. Later
schema changes go in new revisions on top of this one, never in this file.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-14
"""

from __future__ import annotations

from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TYPE question_type AS ENUM ('code', 'mcq', 'sql', 'system_design', 'behavioral')
        """
    )
    op.execute(
        """
        CREATE TYPE submission_status AS ENUM ('queued', 'running', 'completed', 'failed', 'cancelled')
        """
    )
    op.execute(
        """
        CREATE TYPE test_case_outcome AS ENUM ('passed', 'wrong_answer', 'timeout', 'runtime_error', 'compile_error', 'memory_exceeded', 'output_truncated', 'internal_error')
        """
    )
    op.execute(
        """
        CREATE TABLE outbox_events (
            id UUID NOT NULL,
            event_type VARCHAR(80) NOT NULL,
            payload JSONB NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            published_at TIMESTAMP WITH TIME ZONE,
            publish_attempts INTEGER NOT NULL,
            CONSTRAINT pk_outbox_events PRIMARY KEY (id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_outbox_events_unpublished ON outbox_events (created_at) WHERE published_at IS NULL
        """
    )
    op.execute(
        """
        CREATE TABLE processed_events (
            event_id UUID NOT NULL,
            event_type VARCHAR(80) NOT NULL,
            processed_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_processed_events PRIMARY KEY (event_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE submissions (
            user_id UUID NOT NULL,
            question_id UUID NOT NULL,
            session_id UUID,
            room_id UUID,
            idempotency_key VARCHAR(100),
            type question_type NOT NULL,
            language VARCHAR(20),
            source_code TEXT NOT NULL,
            answer JSONB DEFAULT '{}' NOT NULL,
            is_dry_run BOOLEAN DEFAULT false NOT NULL,
            status submission_status NOT NULL,
            attempt INTEGER NOT NULL,
            worker_id VARCHAR(120),
            enqueued_at TIMESTAMP WITH TIME ZONE,
            started_at TIMESTAMP WITH TIME ZONE,
            finished_at TIMESTAMP WITH TIME ZONE,
            queue_wait_ms INTEGER NOT NULL,
            execution_ms INTEGER NOT NULL,
            peak_memory_kb BIGINT NOT NULL,
            score FLOAT NOT NULL,
            max_score FLOAT NOT NULL,
            passed BOOLEAN NOT NULL,
            cases_passed INTEGER NOT NULL,
            cases_total INTEGER NOT NULL,
            compile_output TEXT NOT NULL,
            error_message TEXT NOT NULL,
            ai_review JSONB,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_submissions PRIMARY KEY (id),
            CONSTRAINT user_idempotency UNIQUE (user_id, idempotency_key),
            CONSTRAINT ck_submissions_score_in_range CHECK (score >= 0 AND score <= max_score),
            CONSTRAINT ck_submissions_cases_consistent CHECK (cases_passed <= cases_total),
            CONSTRAINT ck_submissions_attempt_non_negative CHECK (attempt >= 0)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_submissions_created_at ON submissions (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_submissions_inflight ON submissions (started_at) WHERE status IN ('queued', 'running')
        """
    )
    op.execute(
        """
        CREATE INDEX ix_submissions_question_recent ON submissions (question_id, created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_submissions_session ON submissions (session_id, created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_submissions_user_recent ON submissions (user_id, created_at)
        """
    )
    op.execute(
        """
        CREATE TABLE submission_results (
            submission_id UUID NOT NULL,
            test_case_id UUID,
            ordinal INTEGER NOT NULL,
            outcome test_case_outcome NOT NULL,
            execution_ms INTEGER NOT NULL,
            memory_kb BIGINT NOT NULL,
            exit_code INTEGER,
            stdout TEXT NOT NULL,
            stderr TEXT NOT NULL,
            is_visible BOOLEAN DEFAULT false NOT NULL,
            id UUID NOT NULL,
            CONSTRAINT pk_submission_results PRIMARY KEY (id),
            CONSTRAINT submission_ordinal UNIQUE (submission_id, ordinal),
            CONSTRAINT fk_submission_results_submission_id_submissions FOREIGN KEY(submission_id) REFERENCES submissions (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_submission_results_case_outcome ON submission_results (test_case_id, outcome)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS submission_results CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS submissions CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS processed_events CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS outbox_events CASCADE
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS question_type
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS submission_status
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS test_case_outcome
        """
    )
