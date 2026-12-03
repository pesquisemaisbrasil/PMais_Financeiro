"""projeto do Connect com empresa: a empresa daqui de cada empresa do Connect e o projeto ligado

Revision ID: a7c9e1f3b5d2
Revises: f2a8c4d6e1b3
Create Date: 2026-12-01 16:30:00.000000

Fase 6 (parte 1) da integração, antecipada a pedido do Bruno em 01/12/2026 (ADR 0031): o projeto
do Connect com `company` entra em Cadastros na empresa daqui que tem o mesmo `connectCompany`.
`projects.connect_project_id` marca o que veio do Connect: só esses a sincronização cria e atualiza.
`project_refs.connectUpdatedAt` é de onde a busca periódica (`updatedSince`) continua.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7c9e1f3b5d2"
down_revision: str | Sequence[str] | None = "f2a8c4d6e1b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("connectCompany", sa.String(20)))
    op.create_index(
        "uq_companies_connect_company",
        "companies",
        ["connectCompany"],
        unique=True,
        postgresql_where=sa.text('"connectCompany" IS NOT NULL'),
        sqlite_where=sa.text('"connectCompany" IS NOT NULL'),
    )
    op.add_column("projects", sa.Column("connect_project_id", sa.Integer()))
    op.create_index(
        "uq_projects_connect_project",
        "projects",
        ["connect_project_id"],
        unique=True,
        postgresql_where=sa.text("connect_project_id IS NOT NULL"),
        sqlite_where=sa.text("connect_project_id IS NOT NULL"),
    )
    op.add_column("project_refs", sa.Column("connectUpdatedAt", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("project_refs", "connectUpdatedAt")
    op.drop_index("uq_projects_connect_project", table_name="projects")
    op.drop_column("projects", "connect_project_id")
    op.drop_index("uq_companies_connect_company", table_name="companies")
    op.drop_column("companies", "connectCompany")
