"""Baseline schema for the ai service.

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
        CREATE TYPE ai_purpose AS ENUM ('code_review', 'follow_up', 'hint', 'question_gen', 'behavioral_grade', 'session_debrief')
        """
    )
    op.execute(
        """
        CREATE TABLE ai_interactions (
            user_id UUID,
            submission_id UUID,
            session_id UUID,
            room_id UUID,
            purpose ai_purpose NOT NULL,
            provider VARCHAR(40) NOT NULL,
            model VARCHAR(80) NOT NULL,
            prompt_hash VARCHAR(64) NOT NULL,
            prompt TEXT NOT NULL,
            response JSONB DEFAULT '{}' NOT NULL,
            prompt_tokens INTEGER NOT NULL,
            completion_tokens INTEGER NOT NULL,
            latency_ms INTEGER NOT NULL,
            estimated_cost_usd FLOAT NOT NULL,
            ok BOOLEAN DEFAULT true NOT NULL,
            error TEXT NOT NULL,
            cached BOOLEAN DEFAULT false NOT NULL,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_ai_interactions PRIMARY KEY (id),
            CONSTRAINT ck_ai_interactions_tokens_non_negative CHECK (prompt_tokens >= 0 AND completion_tokens >= 0)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_ai_interactions_budget ON ai_interactions (user_id, created_at) WHERE NOT cached AND ok
        """
    )
    op.execute(
        """
        CREATE INDEX ix_ai_interactions_created_at ON ai_interactions (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_ai_interactions_prompt_hash ON ai_interactions (prompt_hash)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_ai_interactions_purpose_time ON ai_interactions (purpose, created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_ai_interactions_submission ON ai_interactions (submission_id)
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


def downgrade() -> None:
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
        DROP TABLE IF EXISTS ai_interactions CASCADE
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS ai_purpose
        """
    )
