"""planilha de pagamento desatualizada (fase 3 da integração)

Revision ID: d5f7a9b1c3e6
Revises: c3e5a7b9d1f4
Create Date: 2026-12-04 16:00:00.000000

A conta Do Connect guarda quando a planilha de pagamento foi baixada pela última vez
(`payables.sheetGeneratedAt`) e quando ela mudou depois disso (`payables.sheetStaleAt`: chave Pix
trocada no Connect, valor, pessoas ou conta cancelada), o que pede outra planilha antes de pagar.
O aviso `interviewer.pix_changed` guarda o id da pessoa no Connect
(`inbound_events.connect_interviewer_id`) até ser tratado e expurgado (35 dias). Nenhuma chave nem
nome. O downgrade tira as três colunas.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d5f7a9b1c3e6"
down_revision: str | Sequence[str] | None = "c3e5a7b9d1f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("payables", sa.Column("sheetGeneratedAt", sa.DateTime(timezone=True)))
    op.add_column("payables", sa.Column("sheetStaleAt", sa.DateTime(timezone=True)))
    op.add_column("inbound_events", sa.Column("connect_interviewer_id", sa.Integer()))


def downgrade() -> None:
    op.drop_column("inbound_events", "connect_interviewer_id")
    op.drop_column("payables", "sheetStaleAt")
    op.drop_column("payables", "sheetGeneratedAt")
