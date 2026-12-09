"""Add malware scan status tracking columns to documents and document_versions.

Revision ID: 20261209_0005
Revises: 20261209_0004
Create Date: 2026-12-09
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261209_0005"
down_revision = "20261209_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.add_column(
            sa.Column("scan_status", sa.String(length=32), server_default="clean", nullable=False)
        )
        batch_op.add_column(sa.Column("scan_engine", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("scan_signature", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("scan_checksum", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("scan_checked_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("document_versions") as batch_op:
        batch_op.add_column(
            sa.Column("scan_status", sa.String(length=32), server_default="clean", nullable=False)
        )
        batch_op.add_column(sa.Column("scan_engine", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("scan_signature", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("scan_checksum", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("scan_checked_at", sa.DateTime(timezone=True), nullable=True))

    # Bind existing pre-0005 rows marked clean to their stored content digest.
    op.execute(
        "UPDATE documents SET scan_checksum = checksum WHERE scan_status = 'clean' AND scan_checksum IS NULL"
    )
    op.execute(
        "UPDATE document_versions SET scan_checksum = checksum WHERE scan_status = 'clean' AND scan_checksum IS NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("document_versions") as batch_op:
        batch_op.drop_column("scan_checked_at")
        batch_op.drop_column("scan_checksum")
        batch_op.drop_column("scan_signature")
        batch_op.drop_column("scan_engine")
        batch_op.drop_column("scan_status")

    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_column("scan_checked_at")
        batch_op.drop_column("scan_checksum")
        batch_op.drop_column("scan_signature")
        batch_op.drop_column("scan_engine")
        batch_op.drop_column("scan_status")
