"""Baseline schema for the room service.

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
        CREATE TYPE room_status AS ENUM ('waiting', 'live', 'ended')
        """
    )
    op.execute(
        """
        CREATE TYPE room_role AS ENUM ('interviewer', 'candidate', 'observer')
        """
    )
    op.execute(
        """
        CREATE TABLE interview_rooms (
            join_code VARCHAR(12) NOT NULL,
            title VARCHAR(200) NOT NULL,
            host_id UUID NOT NULL,
            question_id UUID,
            status room_status NOT NULL,
            language VARCHAR(20) NOT NULL,
            document TEXT NOT NULL,
            document_version BIGINT DEFAULT '0' NOT NULL,
            snapshot_at_version BIGINT DEFAULT '0' NOT NULL,
            started_at TIMESTAMP WITH TIME ZONE,
            ended_at TIMESTAMP WITH TIME ZONE,
            last_activity_at TIMESTAMP WITH TIME ZONE,
            is_recorded BOOLEAN DEFAULT true NOT NULL,
            notes TEXT NOT NULL,
            feedback JSONB DEFAULT '{}' NOT NULL,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_interview_rooms PRIMARY KEY (id),
            CONSTRAINT ck_interview_rooms_version_ordered CHECK (document_version >= snapshot_at_version)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_interview_rooms_created_at ON interview_rooms (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_interview_rooms_host ON interview_rooms (host_id, created_at)
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX ix_interview_rooms_join_code ON interview_rooms (join_code)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_interview_rooms_last_activity_at ON interview_rooms (last_activity_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_interview_rooms_open ON interview_rooms (last_activity_at) WHERE status <> 'ended'
        """
    )
    op.execute(
        """
        CREATE TABLE room_events (
            id BIGSERIAL NOT NULL,
            room_id UUID NOT NULL,
            version BIGINT NOT NULL,
            actor_id UUID,
            event_type VARCHAR(40) NOT NULL,
            payload JSONB DEFAULT '{}' NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_room_events PRIMARY KEY (id),
            CONSTRAINT room_version UNIQUE (room_id, version),
            CONSTRAINT fk_room_events_room_id_interview_rooms FOREIGN KEY(room_id) REFERENCES interview_rooms (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_room_events_created_at ON room_events (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_room_events_replay ON room_events (room_id, version)
        """
    )
    op.execute(
        """
        CREATE TABLE room_participants (
            room_id UUID NOT NULL,
            user_id UUID NOT NULL,
            role room_role NOT NULL,
            joined_at TIMESTAMP WITH TIME ZONE,
            left_at TIMESTAMP WITH TIME ZONE,
            connection_epoch INTEGER NOT NULL,
            id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_room_participants PRIMARY KEY (id),
            CONSTRAINT room_user UNIQUE (room_id, user_id),
            CONSTRAINT fk_room_participants_room_id_interview_rooms FOREIGN KEY(room_id) REFERENCES interview_rooms (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_room_participants_created_at ON room_participants (created_at)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_room_participants_room_role ON room_participants (room_id, role)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS room_participants CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS room_events CASCADE
        """
    )
    op.execute(
        """
        DROP TABLE IF EXISTS interview_rooms CASCADE
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS room_status
        """
    )
    op.execute(
        """
        DROP TYPE IF EXISTS room_role
        """
    )
