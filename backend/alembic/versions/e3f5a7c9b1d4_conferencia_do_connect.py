"""conferência do Connect: a aprovação de cada item do espelho (reunião de 03/12)

Revision ID: e3f5a7c9b1d4
Revises: a8c0e2f4b6d9
Create Date: 2026-12-08 15:00:00.000000

A folha do Connect deixa de virar conta a pagar sozinha: cada lançamento (projeto × data de
pagamento) espera a aprovação do financeiro na Conferência do Connect. `connect_payable_items`
guarda, por item, o valor e o vencimento aprovados, quando e por quem. Só o item aprovado, com o
valor e o vencimento de agora, entra na conta "Do Connect".

O passo de dados dá como aprovados os itens a pagar que já estão numa conta "Do Connect" (sem
quem aprovou): a conta que já existe não muda com a migração. O resto espera a conferência. A
linha da pessoa na conta tem de somar os itens a pagar dela (mesmo tipo e vencimento): o item que
chegou depois da última rodada, ou depois da baixa, não é aprovado sem ninguém ver.
O downgrade tira as colunas: as contas voltam a seguir o espelho inteiro.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e3f5a7c9b1d4"
down_revision: str | Sequence[str] | None = "a8c0e2f4b6d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# o item a pagar que já tem linha numa conta Do Connect viva do mesmo projeto e vencimento, e a
# linha soma exatamente os itens a pagar da pessoa nesse tipo e vencimento
ALREADY_IN_A_PAYABLE = """
UPDATE connect_payable_items
SET approved_amount = amount, approved_due = "dueOn", approved_at = CURRENT_TIMESTAMP
WHERE status = 'a_pagar' AND EXISTS (
    SELECT 1
    FROM payables p
    JOIN payable_items i ON i.payable_id = p.id
    JOIN project_refs r ON r.id = connect_payable_items.project_ref_id
    WHERE p.origin = 'connect'
      AND p."deletedAt" IS NULL
      AND p."canceledAt" IS NULL
      AND p."importKey" LIKE 'connect:' || r.connect_project_id || ':%'
      AND p."dueDate" = connect_payable_items."dueOn"
      AND i.connect_interviewer_id = connect_payable_items.connect_interviewer_id
      AND (i."documentType" = 'Adiantamento') = (connect_payable_items.kind = 'adiantamento')
      AND i.amount = (
          SELECT SUM(c.amount)
          FROM connect_payable_items c
          WHERE c.project_ref_id = connect_payable_items.project_ref_id
            AND c."dueOn" = connect_payable_items."dueOn"
            AND c.connect_interviewer_id = connect_payable_items.connect_interviewer_id
            AND c.kind = connect_payable_items.kind
            AND c.status = 'a_pagar'
      )
)
"""


def upgrade() -> None:
    op.add_column(
        "connect_payable_items", sa.Column("approved_amount", sa.Numeric(10, 2), nullable=True)
    )
    op.add_column("connect_payable_items", sa.Column("approved_due", sa.Date(), nullable=True))
    op.add_column(
        "connect_payable_items",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("connect_payable_items", sa.Column("approved_by_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_connect_payable_items_approved_by_id",
        "connect_payable_items",
        "users",
        ["approved_by_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.execute(ALREADY_IN_A_PAYABLE)


def downgrade() -> None:
    op.drop_constraint(
        "fk_connect_payable_items_approved_by_id", "connect_payable_items", type_="foreignkey"
    )
    op.drop_column("connect_payable_items", "approved_by_id")
    op.drop_column("connect_payable_items", "approved_at")
    op.drop_column("connect_payable_items", "approved_due")
    op.drop_column("connect_payable_items", "approved_amount")
