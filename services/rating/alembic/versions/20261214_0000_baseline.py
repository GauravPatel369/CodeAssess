"""Baseline schema for the rating service.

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
        CREATE TABLE question_ratings (
            question_id UUID NOT NULL,
            rating FLOAT NOT NULL,
            attempt_count INTEGER NOT NULL,
            pass_count INTEGER NOT NULL,
            CONSTRAINT pk_question_ratings PRIMARY KEY (question_id),
            CONSTRAINT ck_question_ratings_pass_le_attempt CHECK (pass_count <= attempt_count)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE solved_questions (
            user_id UUID NOT NULL,
            question_id UUID NOT NULL,
            solved_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_solved_questions PRIMARY KEY (user_id, question_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE topic_mastery (
            user_id UUID NOT NULL,
            topic VARCHAR(80) NOT NULL,
            rating FLOAT NOT NULL,
            attempts INTEGER NOT NULL,
            passes INTEGER NOT NULL,
            last_difficulty difficulty,
            last_attempted_at TIMESTAMP WITH TIME ZONE,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_topic_mastery PRIMARY KEY (id),
            CONSTRAINT user_topic UNIQUE (user_id, topic),
            CONSTRAINT ck_topic_mastery_passes_le_attempts CHECK (passes <= attempts)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_topic_mastery_created_at ON topic_mastery (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_topic_mastery_user ON topic_mastery (user_id, rating)
        """
    )
    op.execute(
        """
        CREATE TABLE user_ratings (
            user_id UUID NOT NULL,
            rating FLOAT NOT NULL,
            attempts INTEGER NOT NULL,
            version INTEGER NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_user_ratings PRIMARY KEY (user_id),
            CONSTRAINT ck_user_ratings_rating_non_negative CHECK (rating >= 0)
        )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS user_ratings CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS topic_mastery CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS solved_questions CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS question_ratings CASCADE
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
        DROP TYPE IF EXISTS difficulty
        """
    )
