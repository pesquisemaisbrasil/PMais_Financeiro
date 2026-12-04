"""eventos do Connect e conferência diária: inbound_events, connect_feed_cursor e
connect_reconciliation_diffs

Revision ID: e8b0c2d4f6a8
Revises: d4f6b8a0c2e3
Create Date: 2026-12-03 21:00:00.000000

Fase 2 da integração com o P+ Connect: o webhook e o feed guardam cada aviso uma vez por `eventId`
(`inbound_events`, só o tipo e o projeto ou a baixa a reler), o feed guarda até onde leu
(`connect_feed_cursor`) e a conferência diária guarda a diferença que achou entre o espelho e o
Connect (`connect_reconciliation_diffs`, mostrada em Divergências). Nada de nome nem chave.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e8b0c2d4f6a8"
down_revision: str | Sequence[str] | None = "d4f6b8a0c2e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "inbound_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("eventId", sa.String(length=64), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.String(length=60), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("occurredAt", sa.DateTime(timezone=True), nullable=False),
        sa.Column("connect_project_id", sa.Integer(), nullable=True),
        sa.Column("paymentRef", sa.String(length=64), nullable=True),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("receivedAt", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("processedAt", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("eventId"),
    )
    for column in ("id", "seq", "processedAt"):
        op.create_index(op.f(f"ix_inbound_events_{column}"), "inbound_events", [column])

    op.create_table(
        "connect_feed_cursor",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("readAt", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "connect_reconciliation_diffs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_ref_id", sa.Integer(), nullable=False),
        sa.Column("firstSeenOn", sa.Date(), nullable=False),
        sa.Column("lastSeenOn", sa.Date(), nullable=False),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("resolvedAt", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_id", sa.Integer(), nullable=True),
        sa.Column("resolutionNote", sa.String(length=500), nullable=True),
        sa.Column("createdAt", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["project_ref_id"], ["project_refs.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["resolved_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("id", "project_ref_id"):
        op.create_index(
            op.f(f"ix_connect_reconciliation_diffs_{column}"),
            "connect_reconciliation_diffs",
            [column],
        )
    op.create_index(
        "uq_connect_reconciliation_diffs_open",
        "connect_reconciliation_diffs",
        ["project_ref_id"],
        unique=True,
        postgresql_where=sa.text('"resolvedAt" IS NULL'),
        sqlite_where=sa.text('"resolvedAt" IS NULL'),
    )


def downgrade() -> None:
    op.drop_table("connect_reconciliation_diffs")
    op.drop_table("connect_feed_cursor")
    op.drop_table("inbound_events")
