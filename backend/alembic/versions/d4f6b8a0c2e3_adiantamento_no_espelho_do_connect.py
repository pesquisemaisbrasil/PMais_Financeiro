"""adiantamento no espelho do Connect: connect_payable_items guarda entrevista ou adiantamento

Revision ID: d4f6b8a0c2e3
Revises: c2e4a6b8d0f1
Create Date: 2026-12-03 18:00:00.000000

Fase 1 da integração (Q63, decisões do Bruno de 03/12): o Financeiro paga o adiantamento na mesma
baixa das entrevistas. Ele entra no mesmo espelho, com `kind = 'adiantamento'` e o id do Connect em
`connect_advance_id`, para a alocação do Pix, a fila da conciliação e a baixa funcionarem iguais.
Só ids, valores, datas e situação: nada de nome nem chave. As linhas existentes viram `entrevista`.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d4f6b8a0c2e3"
down_revision: str | Sequence[str] | None = "c2e4a6b8d0f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK = (
    "(kind = 'entrevista' AND connect_interview_id IS NOT NULL AND connect_advance_id IS NULL) "
    "OR (kind = 'adiantamento' AND connect_advance_id IS NOT NULL "
    "AND connect_interview_id IS NULL)"
)


def upgrade() -> None:
    op.add_column(
        "connect_payable_items",
        sa.Column("kind", sa.String(length=20), nullable=False, server_default="entrevista"),
    )
    op.add_column("connect_payable_items", sa.Column("connect_advance_id", sa.Integer()))
    op.create_unique_constraint(
        "connect_payable_items_connect_advance_id_key",
        "connect_payable_items",
        ["connect_advance_id"],
    )
    op.alter_column(
        "connect_payable_items", "connect_interview_id", existing_type=sa.Integer(), nullable=True
    )
    op.create_check_constraint("ck_connect_payable_items_kind", "connect_payable_items", CHECK)


def downgrade() -> None:
    # Falha se já houver adiantamento no espelho: apagá-lo perderia a baixa que ele recebeu.
    op.drop_constraint("ck_connect_payable_items_kind", "connect_payable_items", type_="check")
    op.alter_column(
        "connect_payable_items", "connect_interview_id", existing_type=sa.Integer(), nullable=False
    )
    op.drop_constraint(
        "connect_payable_items_connect_advance_id_key", "connect_payable_items", type_="unique"
    )
    op.drop_column("connect_payable_items", "connect_advance_id")
    op.drop_column("connect_payable_items", "kind")
