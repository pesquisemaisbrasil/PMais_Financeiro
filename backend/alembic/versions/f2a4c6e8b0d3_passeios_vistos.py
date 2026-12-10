"""passeios já vistos por pessoa (Bruno, 09/12)

Revision ID: f2a4c6e8b0d3
Revises: d9e1f3a5c7b9
Create Date: 2026-12-09 18:00:00.000000

O passeio ("Conhecer o sistema" e o de cada tela) abre sozinho só no primeiro acesso de quem é
novo, uma vez por pessoa em qualquer computador. `users.toursSeen` guarda os passeios já vistos,
separados por vírgula. Quem já entrou alguma vez (`lastSignedInAt`) recebe "*" (já viu todos) e não
vê nada abrir; quem foi cadastrado e ainda não entrou, e quem for cadastrado depois, começa sem
nenhum. O downgrade só tira a coluna.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2a4c6e8b0d3"
down_revision: str | Sequence[str] | None = "d9e1f3a5c7b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("toursSeen", sa.Text(), nullable=False, server_default=""),
    )
    op.execute(sa.text('UPDATE users SET "toursSeen" = \'*\' WHERE "lastSignedInAt" IS NOT NULL'))


def downgrade() -> None:
    op.drop_column("users", "toursSeen")
