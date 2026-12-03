"""dados do projeto do Connect no espelho: tudo o que o Connect manda do projeto

Revision ID: b9d1f3a5c7e0
Revises: a7c9e1f3b5d2
Create Date: 2026-12-02 09:00:00.000000

Pedido do Bruno em 02/12/2026 (ADR 0031): o projeto do Connect chega com os campos que tem lá e o
Financeiro não os altera; o cadastro é completado aqui (cliente, unidade, centro de custo). O espelho
(`project_refs`) guarda o que vem do Connect, para mostrar só de leitura. Nada disso é dado pessoal:
o cliente é uma empresa contratante.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b9d1f3a5c7e0"
down_revision: str | Sequence[str] | None = "a7c9e1f3b5d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("code", sa.String(30)),
    ("roc", sa.String(30)),
    ("status", sa.String(20)),
    ("company", sa.String(20)),
    ("clientCode", sa.String(10)),
    ("clientName", sa.String(120)),
    ("startDate", sa.Date()),
    ("finishDate", sa.Date()),
    ("valuePerInterview", sa.Numeric(12, 2)),
    ("budget", sa.Numeric(14, 2)),
)


def upgrade() -> None:
    for name, kind in COLUMNS:
        op.add_column("project_refs", sa.Column(name, kind))


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("project_refs", name)
