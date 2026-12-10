"""Add ingestion provenance columns and tenant-isolated source_chunks table.

Revision ID: 20261210_0006
Revises: 20261209_0005
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261210_0006"
down_revision = "20261209_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    with op.batch_alter_table("documents") as batch_op:
        batch_op.add_column(
            sa.Column("parse_status", sa.String(length=32), server_default="pending", nullable=False)
        )
        batch_op.add_column(
            sa.Column("extraction_status", sa.String(length=32), server_default="pending", nullable=False)
        )
        batch_op.add_column(sa.Column("parser_name", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("parser_version", sa.String(length=32), nullable=True))
        batch_op.add_column(
            sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False)
        )
        batch_op.add_column(sa.Column("ingestion_error", sa.String(length=500), nullable=True))

    with op.batch_alter_table("document_versions") as batch_op:
        batch_op.add_column(sa.Column("parser_name", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("parser_version", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("chunker_version", sa.String(length=32), nullable=True))
        batch_op.add_column(
            sa.Column("parse_status", sa.String(length=32), server_default="pending", nullable=False)
        )
        batch_op.add_column(
            sa.Column("extraction_status", sa.String(length=32), server_default="pending", nullable=False)
        )
        batch_op.add_column(sa.Column("page_count", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False)
        )
        batch_op.add_column(sa.Column("ingestion_error", sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column("parsed_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("source_records") as batch_op:
        batch_op.add_column(sa.Column("parser_name", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("parser_version", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("chunker_version", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("content_checksum", sa.String(length=128), nullable=True))

    op.create_table(
        "source_chunks",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=True),
        sa.Column("document_version_id", sa.String(length=36), nullable=True),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_checksum", sa.String(length=128), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("section_title", sa.String(length=300), nullable=True),
        sa.Column("row_range", sa.String(length=120), nullable=True),
        sa.Column("start_char", sa.Integer(), nullable=False),
        sa.Column("end_char", sa.Integer(), nullable=False),
        sa.Column("token_estimate", sa.Integer(), nullable=False),
        sa.Column("parser_version", sa.String(length=32), nullable=False),
        sa.Column("chunker_version", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["document_version_id"], ["document_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["source_id"], ["source_records.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_id", "chunker_version", "chunk_index", name="uq_source_chunk_version_index"
        ),
    )
    op.create_index(op.f("ix_source_chunks_document_id"), "source_chunks", ["document_id"])
    op.create_index(
        op.f("ix_source_chunks_document_version_id"), "source_chunks", ["document_version_id"]
    )
    op.create_index(
        op.f("ix_source_chunks_organization_id"), "source_chunks", ["organization_id"]
    )
    op.create_index(op.f("ix_source_chunks_project_id"), "source_chunks", ["project_id"])
    op.create_index(op.f("ix_source_chunks_source_id"), "source_chunks", ["source_id"])

    with op.batch_alter_table("knowledge_facts") as batch_op:
        batch_op.add_column(sa.Column("chunk_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("location_label", sa.String(length=160), nullable=True))
        batch_op.add_column(sa.Column("confidence", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column("contradicts_fact_ids_json", sa.Text(), server_default="[]", nullable=False)
        )
        batch_op.create_index(op.f("ix_knowledge_facts_chunk_id"), ["chunk_id"])
        batch_op.create_foreign_key(
            "fk_knowledge_facts_chunk_id",
            "source_chunks",
            ["chunk_id"],
            ["id"],
            ondelete="SET NULL",
        )

    if bind.dialect.name == "postgresql":
        op.execute('ALTER TABLE "source_chunks" ENABLE ROW LEVEL SECURITY;')
        op.execute('ALTER TABLE "source_chunks" FORCE ROW LEVEL SECURITY;')
        op.execute(
            """
            CREATE POLICY "source_chunks_tenant_isolation"
            ON "source_chunks"
            USING (
                organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
            )
            WITH CHECK (
                organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
            );
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute('DROP POLICY IF EXISTS "source_chunks_tenant_isolation" ON "source_chunks";')
        op.execute('ALTER TABLE "source_chunks" NO FORCE ROW LEVEL SECURITY;')
        op.execute('ALTER TABLE "source_chunks" DISABLE ROW LEVEL SECURITY;')

    with op.batch_alter_table("knowledge_facts") as batch_op:
        batch_op.drop_constraint("fk_knowledge_facts_chunk_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_knowledge_facts_chunk_id"))
        batch_op.drop_column("contradicts_fact_ids_json")
        batch_op.drop_column("confidence")
        batch_op.drop_column("location_label")
        batch_op.drop_column("chunk_id")

    op.drop_index(op.f("ix_source_chunks_source_id"), table_name="source_chunks")
    op.drop_index(op.f("ix_source_chunks_project_id"), table_name="source_chunks")
    op.drop_index(op.f("ix_source_chunks_organization_id"), table_name="source_chunks")
    op.drop_index(op.f("ix_source_chunks_document_version_id"), table_name="source_chunks")
    op.drop_index(op.f("ix_source_chunks_document_id"), table_name="source_chunks")
    op.drop_table("source_chunks")

    with op.batch_alter_table("source_records") as batch_op:
        batch_op.drop_column("content_checksum")
        batch_op.drop_column("chunker_version")
        batch_op.drop_column("parser_version")
        batch_op.drop_column("parser_name")

    with op.batch_alter_table("document_versions") as batch_op:
        batch_op.drop_column("parsed_at")
        batch_op.drop_column("ingestion_error")
        batch_op.drop_column("chunk_count")
        batch_op.drop_column("page_count")
        batch_op.drop_column("extraction_status")
        batch_op.drop_column("parse_status")
        batch_op.drop_column("chunker_version")
        batch_op.drop_column("parser_version")
        batch_op.drop_column("parser_name")

    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_column("ingestion_error")
        batch_op.drop_column("chunk_count")
        batch_op.drop_column("parser_version")
        batch_op.drop_column("parser_name")
        batch_op.drop_column("extraction_status")
        batch_op.drop_column("parse_status")
