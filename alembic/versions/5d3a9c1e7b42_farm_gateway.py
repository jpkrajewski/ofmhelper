# Copyright (C) 2026 jpkrajewski

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "5d3a9c1e7b42"
down_revision = "a0b1c2d3e4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "farm_macs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("transport", sa.Text(), nullable=False),
        sa.Column("public_key", sa.Text(), nullable=True),
        sa.Column("ticket_key", sa.Text(), nullable=False),
        sa.Column("identity_sig", sa.Text(), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("health", postgresql.JSONB(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'revoked')",
            name="ck_farm_macs_status",
        ),
        sa.CheckConstraint(
            "transport IN ('ssh', 'frp', 'wireguard')",
            name="ck_farm_macs_transport",
        ),
        sa.CheckConstraint("seq BETWEEN 1 AND 250", name="ck_farm_macs_seq"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("seq", name="uq_farm_macs_seq"),
    )
    op.create_index(
        "uq_farm_macs_public_key",
        "farm_macs",
        ["public_key"],
        unique=True,
        postgresql_where=sa.text("public_key IS NOT NULL"),
    )
    op.create_table(
        "farm_enroll_codes",
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("mac_id", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["mac_id"], ["farm_macs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("code_hash"),
    )
    op.create_index("ix_farm_enroll_codes_mac", "farm_enroll_codes", ["mac_id"])
    op.create_table(
        "farm_handoffs",
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("mac_id", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["mac_id"], ["farm_macs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("code_hash"),
    )
    op.create_index("ix_farm_handoffs_user", "farm_handoffs", ["user_id"])
    op.create_index("ix_farm_handoffs_mac", "farm_handoffs", ["mac_id"])
    op.create_table(
        "farm_sessions",
        sa.Column("id_hash", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("credential_stamp", sa.Text(), nullable=False, server_default=""),
        sa.Column("client_address", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.Text(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id_hash"),
    )
    op.create_index("ix_farm_sessions_user", "farm_sessions", ["user_id"])
    op.create_index("ix_farm_sessions_expires", "farm_sessions", ["expires_at"])
    op.create_table(
        "farm_audit",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column(
            "happened_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("user_email", sa.Text(), nullable=False),
        sa.Column("mac_id", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("client_address", sa.Text(), nullable=False),
        sa.Column(
            "websocket",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_farm_audit_happened", "farm_audit", ["happened_at"])


def downgrade() -> None:
    op.drop_table("farm_audit")
    op.drop_table("farm_sessions")
    op.drop_table("farm_handoffs")
    op.drop_table("farm_enroll_codes")
    op.drop_table("farm_macs")
