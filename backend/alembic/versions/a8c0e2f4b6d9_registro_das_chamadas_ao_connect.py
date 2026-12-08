"""registro das chamadas ao Connect (fase 5 da integração)

Revision ID: a8c0e2f4b6d9
Revises: e7a9c1b3d5f8
Create Date: 2026-12-07 17:00:00.000000

`integration_call_logs` guarda uma linha por chamada da integração com o P+ Connect: cada tentativa
do Financeiro ao Connect (`saida`) e cada aviso do webhook (`entrada`). Só direção, método, rota sem
ids, HTTP ou tipo da falha, duração, `requestId` e tentativa: nunca corpo, parâmetros nem
cabeçalhos. Apagada depois de 90 dias. O downgrade tira a tabela (o registro é só operacional).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a8c0e2f4b6d9"
down_revision: str | Sequence[str] | None = "e7a9c1b3d5f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "integration_call_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("route", sa.String(length=120), nullable=False),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("failure", sa.String(length=20), nullable=True),
        sa.Column("durationMs", sa.Integer(), nullable=False),
        sa.Column("requestId", sa.String(length=64), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column(
            "createdAt", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_integration_call_logs_createdAt"), "integration_call_logs", ["createdAt"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_integration_call_logs_createdAt"), table_name="integration_call_logs")
    op.drop_table("integration_call_logs")
