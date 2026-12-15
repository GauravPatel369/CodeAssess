"""Baseline schema for the assessment service.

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
        CREATE TYPE difficulty AS ENUM ('easy', 'medium', 'hard')
        """
    )
    op.execute(
        """
        CREATE TYPE session_status AS ENUM ('active', 'submitted', 'auto_submitted', 'expired', 'abandoned')
        """
    )
    op.execute(
        """
        CREATE TYPE question_type AS ENUM ('code', 'mcq', 'sql', 'system_design', 'behavioral')
        """
    )
    op.execute(
        """
        CREATE TYPE violation_kind AS ENUM ('tab_blur', 'fullscreen_exit', 'paste_large', 'copy', 'devtools', 'multiple_sessions')
        """
    )
    op.execute(
        """
        CREATE TYPE violation_action AS ENUM ('warned', 'logged', 'auto_submitted')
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
        CREATE TABLE test_sessions (
            user_id UUID NOT NULL,
            topics VARCHAR(80)[] DEFAULT '{}' NOT NULL,
            question_types VARCHAR(20)[] DEFAULT '{}' NOT NULL,
            target_difficulty difficulty,
            is_adaptive BOOLEAN DEFAULT false NOT NULL,
            duration_seconds INTEGER NOT NULL,
            starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
            ends_at TIMESTAMP WITH TIME ZONE NOT NULL,
            submitted_at TIMESTAMP WITH TIME ZONE,
            finalised_at TIMESTAMP WITH TIME ZONE,
            status session_status NOT NULL,
            violation_count INTEGER NOT NULL,
            total_score FLOAT NOT NULL,
            max_score FLOAT NOT NULL,
            debrief JSONB DEFAULT '{}' NOT NULL,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_test_sessions PRIMARY KEY (id),
            CONSTRAINT ck_test_sessions_window_ordered CHECK (ends_at > starts_at),
            CONSTRAINT ck_test_sessions_duration_range CHECK (duration_seconds BETWEEN 60 AND 21600),
            CONSTRAINT ck_test_sessions_violations_non_negative CHECK (violation_count >= 0)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_test_sessions_created_at ON test_sessions (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_test_sessions_expiring ON test_sessions (ends_at) WHERE status = 'active'
        """
    )
    op.execute(
        """
        CREATE INDEX ix_test_sessions_unfinalised ON test_sessions (submitted_at) WHERE status <> 'active' AND finalised_at IS NULL
        """
    )
    op.execute(
        """
        CREATE INDEX ix_test_sessions_user_recent ON test_sessions (user_id, created_at)
        """
    )
    op.execute(
        """
        CREATE TABLE session_items (
            session_id UUID NOT NULL,
            question_id UUID NOT NULL,
            ordinal INTEGER NOT NULL,
            question_type question_type NOT NULL,
            topic VARCHAR(80) NOT NULL,
            question_snapshot JSONB DEFAULT '{}' NOT NULL,
            draft_language VARCHAR(20),
            draft_code TEXT NOT NULL,
            draft_answer JSONB DEFAULT '{}' NOT NULL,
            last_saved_at TIMESTAMP WITH TIME ZONE,
            final_submission_id UUID,
            grade_status VARCHAR(20),
            graded_at TIMESTAMP WITH TIME ZONE,
            score FLOAT NOT NULL,
            max_score FLOAT NOT NULL,
            time_spent_ms INTEGER NOT NULL,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_session_items PRIMARY KEY (id),
            CONSTRAINT session_ordinal UNIQUE (session_id, ordinal),
            CONSTRAINT session_question UNIQUE (session_id, question_id),
            CONSTRAINT ck_session_items_score_in_range CHECK (score >= 0 AND score <= max_score),
            CONSTRAINT fk_session_items_session_id_test_sessions FOREIGN KEY(session_id) REFERENCES test_sessions (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_session_items_created_at ON session_items (created_at)
        """
    )
    op.execute(
        """
        CREATE TABLE violations (
            session_id UUID NOT NULL,
            user_id UUID NOT NULL,
            kind violation_kind NOT NULL,
            action violation_action NOT NULL,
            running_count INTEGER NOT NULL,
            detail JSONB DEFAULT '{}' NOT NULL,
            request_id VARCHAR(64),
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_violations PRIMARY KEY (id),
            CONSTRAINT fk_violations_session_id_test_sessions FOREIGN KEY(session_id) REFERENCES test_sessions (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_violations_created_at ON violations (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_violations_session_time ON violations (session_id, created_at)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS violations CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS session_items CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS test_sessions CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS processed_events CASCADE
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS difficulty
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS session_status
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS question_type
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS violation_kind
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS violation_action
        """
    )
