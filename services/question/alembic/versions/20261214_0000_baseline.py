"""Baseline schema for the question service.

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
        CREATE TYPE difficulty AS ENUM ('easy', 'medium', 'hard')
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
        CREATE TABLE questions (
            slug VARCHAR(140) NOT NULL,
            title VARCHAR(200) NOT NULL,
            prompt TEXT NOT NULL,
            constraints_md TEXT NOT NULL,
            type question_type NOT NULL,
            difficulty difficulty NOT NULL,
            topic VARCHAR(80) NOT NULL,
            tags VARCHAR(40)[] DEFAULT '{}' NOT NULL,
            rating FLOAT NOT NULL,
            attempt_count INTEGER NOT NULL,
            pass_count INTEGER NOT NULL,
            time_limit_ms INTEGER NOT NULL,
            memory_limit_mb INTEGER NOT NULL,
            allowed_languages VARCHAR(20)[] DEFAULT '{}' NOT NULL,
            starter_code JSONB DEFAULT '{}' NOT NULL,
            reference_solution TEXT,
            payload JSONB DEFAULT '{}' NOT NULL,
            is_active BOOLEAN NOT NULL,
            is_ai_generated BOOLEAN NOT NULL,
            created_by_id UUID,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_questions PRIMARY KEY (id),
            CONSTRAINT ck_questions_pass_le_attempt CHECK (pass_count <= attempt_count),
            CONSTRAINT ck_questions_time_limit_range CHECK (time_limit_ms BETWEEN 100 AND 60000),
            CONSTRAINT ck_questions_memory_limit_range CHECK (memory_limit_mb BETWEEN 16 AND 2048),
            CONSTRAINT uq_questions_slug UNIQUE (slug)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_questions_created_at ON questions (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_questions_fts ON questions USING gin (to_tsvector('english', title || ' ' || prompt))
        """
    )
    op.execute(
        """
        CREATE INDEX ix_questions_selector ON questions (type, difficulty, rating) WHERE is_active
        """
    )
    op.execute(
        """
        CREATE INDEX ix_questions_tags ON questions USING gin (tags)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_questions_topic ON questions (topic)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_questions_topic_active ON questions (topic, difficulty) WHERE is_active
        """
    )
    op.execute(
        """
        CREATE TABLE test_cases (
            question_id UUID NOT NULL,
            ordinal INTEGER NOT NULL,
            stdin TEXT NOT NULL,
            expected_stdout TEXT NOT NULL,
            is_sample BOOLEAN NOT NULL,
            weight FLOAT NOT NULL,
            explanation TEXT NOT NULL,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_test_cases PRIMARY KEY (id),
            CONSTRAINT question_ordinal UNIQUE (question_id, ordinal),
            CONSTRAINT ck_test_cases_weight_positive CHECK (weight > 0),
            CONSTRAINT fk_test_cases_question_id_questions FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_test_cases_created_at ON test_cases (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_test_cases_sample ON test_cases (question_id) WHERE is_sample
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS test_cases CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS questions CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS processed_events CASCADE
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS question_type
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS difficulty
        """
    )
