"""Baseline schema for the auth service.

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
        CREATE TYPE user_role AS ENUM ('student', 'interviewer', 'admin')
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
        CREATE TABLE users (
            email VARCHAR(320) NOT NULL,
            display_name VARCHAR(120) NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            role user_role NOT NULL,
            is_active BOOLEAN NOT NULL,
            last_login_at TIMESTAMP WITH TIME ZONE,
            rating FLOAT NOT NULL,
            rating_version INTEGER DEFAULT '0' NOT NULL,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_users PRIMARY KEY (id),
            CONSTRAINT ck_users_email_shape CHECK (position('@' in email) > 1),
            CONSTRAINT ck_users_rating_non_negative CHECK (rating >= 0)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_users_active_recent ON users (created_at) WHERE is_active
        """
    )
    op.execute(
        """
        CREATE INDEX ix_users_created_at ON users (created_at)
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX ix_users_email ON users (email)
        """
    )
    op.execute(
        """
        CREATE TABLE refresh_tokens (
            user_id UUID NOT NULL,
            token_hash VARCHAR(64) NOT NULL,
            family_id UUID NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            revoked_at TIMESTAMP WITH TIME ZONE,
            replaced_by UUID,
            user_agent VARCHAR(255),
            ip_address VARCHAR(45),
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_refresh_tokens PRIMARY KEY (id),
            CONSTRAINT fk_refresh_tokens_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
            CONSTRAINT uq_refresh_tokens_token_hash UNIQUE (token_hash)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_refresh_tokens_created_at ON refresh_tokens (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_refresh_tokens_family_id ON refresh_tokens (family_id)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_refresh_tokens_user_active ON refresh_tokens (user_id, expires_at)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS refresh_tokens CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS users CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS processed_events CASCADE
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS user_role
        """
    )
