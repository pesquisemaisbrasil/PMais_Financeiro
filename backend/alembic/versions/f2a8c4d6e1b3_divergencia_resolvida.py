"""divergência resolvida: quem marcou, quando e o que foi feito

Revision ID: f2a8c4d6e1b3
Revises: e5c9a1b7d2f4
Create Date: 2026-11-30 17:00:00.000000

Pedido do Bruno em 30/11/2026: marcar a baixa recusada pelo Connect como resolvida. Só registra; o
pagamento e a reserva das entrevistas continuam como estão.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2a8c4d6e1b3"
down_revision: str | Sequence[str] | None = "e5c9a1b7d2f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("payment_requests", sa.Column("resolvedAt", sa.DateTime(timezone=True)))
    op.add_column("payment_requests", sa.Column("resolved_by_id", sa.Integer()))
    op.add_column("payment_requests", sa.Column("resolutionNote", sa.String(500)))
    op.create_foreign_key(
        "fk_payment_requests_resolved_by",
        "payment_requests",
        "users",
        ["resolved_by_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_payment_requests_resolved_by", "payment_requests", type_="foreignkey"
    )
    op.drop_column("payment_requests", "resolutionNote")
    op.drop_column("payment_requests", "resolved_by_id")
    op.drop_column("payment_requests", "resolvedAt")
