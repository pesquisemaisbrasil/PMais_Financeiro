"""desfazer baixa pelo Connect (fase 4 da integração, Q4)

Revision ID: e7a9c1b3d5f8
Revises: d5f7a9b1c3e6
Create Date: 2026-12-07 14:00:00.000000

`payment_reversals` guarda o pedido para desfazer no Connect uma baixa aplicada: motivo (o banco
devolveu o Pix, ou baixa na pessoa ou nos itens errados), nota sem dado pessoal, dia, quem pediu e
o estado do envio. `receipt_allocations.reversedAt` marca a alocação da baixa desfeita, que fica
guardada como prova; por isso o "um item é pago uma vez só" passa a valer só entre as alocações que
valem (índice parcial no lugar da restrição única). O downgrade volta a restrição e tira a tabela e
a coluna; ele recusa, sem mexer em nada, se já houver baixa desfeita.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7a9c1b3d5f8"
down_revision: str | Sequence[str] | None = "d5f7a9b1c3e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")
ACTIVE = sa.text('"reversedAt" IS NULL')
OPEN = sa.text("status <> 'recusada'")


def upgrade() -> None:
    op.add_column("receipt_allocations", sa.Column("reversedAt", sa.DateTime(timezone=True)))
    op.drop_constraint(
        "receipt_allocations_payable_item_id_key", "receipt_allocations", type_="unique"
    )
    op.create_index(
        "uq_receipt_allocations_item_active",
        "receipt_allocations",
        ["payable_item_id"],
        unique=True,
        postgresql_where=ACTIVE,
    )
    op.create_table(
        "payment_reversals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("reversalRef", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=255), nullable=False),
        sa.Column("reversedOn", sa.Date(), nullable=False),
        sa.Column("requested_by_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lastError", sa.String(length=255), nullable=True),
        sa.Column("sentAt", sa.DateTime(timezone=True), nullable=True),
        sa.Column("appliedAt", sa.DateTime(timezone=True), nullable=True),
        sa.Column("createdAt", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["payment_requests.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requested_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reversalRef"),
    )
    op.create_index(op.f("ix_payment_reversals_id"), "payment_reversals", ["id"])
    op.create_index(op.f("ix_payment_reversals_request_id"), "payment_reversals", ["request_id"])
    op.create_index(op.f("ix_payment_reversals_status"), "payment_reversals", ["status"])
    op.create_index(
        "uq_payment_reversals_request_open",
        "payment_reversals",
        ["request_id"],
        unique=True,
        postgresql_where=OPEN,
    )


def downgrade() -> None:
    # com baixa desfeita, o código de antes não entende os estados novos (desfeito, devolvido,
    # desfeita) e a reserva desfeita voltaria a prender as entrevistas: recusa, sem mexer em nada
    undone = op.get_bind().execute(
        sa.text('SELECT COUNT(*) FROM receipt_allocations WHERE "reversedAt" IS NOT NULL')
    )
    if undone.scalar():
        raise RuntimeError(
            "Há baixas desfeitas pelo Connect: o downgrade da fase 4 apagaria essa história"
        )
    op.drop_index("uq_payment_reversals_request_open", table_name="payment_reversals")
    op.drop_index(op.f("ix_payment_reversals_status"), table_name="payment_reversals")
    op.drop_index(op.f("ix_payment_reversals_request_id"), table_name="payment_reversals")
    op.drop_index(op.f("ix_payment_reversals_id"), table_name="payment_reversals")
    op.drop_table("payment_reversals")
    op.drop_index("uq_receipt_allocations_item_active", table_name="receipt_allocations")
    op.create_unique_constraint(
        "receipt_allocations_payable_item_id_key", "receipt_allocations", ["payable_item_id"]
    )
    op.drop_column("receipt_allocations", "reversedAt")
