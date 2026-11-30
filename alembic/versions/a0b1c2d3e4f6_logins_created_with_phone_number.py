# Copyright (C) 2026 jpkrajewski

import sqlalchemy as sa

from alembic import op

revision = "a0b1c2d3e4f6"
down_revision = "f9a0b1c2d3e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "logins",
        sa.Column("created_with_phone_number", sa.String(length=32), nullable=True),
    )
    op.execute("ALTER TABLE logins DISABLE TRIGGER logins_stamp")
    op.execute(
        """
        UPDATE logins
        SET created_with_phone_number = first_phone.phone_number
        FROM (
            SELECT DISTINCT ON (device_logins.login_id)
                device_logins.login_id,
                devices.phone_number
            FROM device_logins
            JOIN devices ON devices.id = device_logins.device_id
            WHERE devices.phone_number <> ''
            ORDER BY device_logins.login_id, device_logins.created_at
        ) AS first_phone
        WHERE logins.id = first_phone.login_id
        """,
    )
    op.execute("ALTER TABLE logins ENABLE TRIGGER logins_stamp")


def downgrade() -> None:
    op.drop_column("logins", "created_with_phone_number")
