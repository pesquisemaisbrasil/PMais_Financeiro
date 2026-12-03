"""histórico da conta feito pelo sistema: payable_events.user_id pode ficar vazio

Revision ID: c2e4a6b8d0f1
Revises: b9d1f3a5c7e0
Create Date: 2026-12-03 15:00:00.000000

A folha do Connect (03/12) cria, muda e cancela contas sozinha. O histórico registra isso sem
usuário, e a tela mostra "P+ Connect" como autor. As linhas existentes não mudam.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c2e4a6b8d0f1"
down_revision: str | Sequence[str] | None = "b9d1f3a5c7e0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("payable_events", "user_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    # Falha de propósito se já houver histórico feito pelo sistema: inventar um autor seria falso e
    # o histórico só recebe linhas novas. Desligue a folha e decida antes de voltar.
    op.alter_column("payable_events", "user_id", existing_type=sa.Integer(), nullable=False)
