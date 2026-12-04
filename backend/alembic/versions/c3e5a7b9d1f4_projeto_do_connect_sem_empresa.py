"""projeto do Connect sem empresa: sai a ligação da empresa daqui com a do Connect

Revision ID: c3e5a7b9d1f4
Revises: e8b0c2d4f6a8
Create Date: 2026-12-04 10:00:00.000000

O Connect deixou de mandar a empresa que fatura (`company`, PR #197 do Connect, pergunta 136
revisada em 01/12): a empresa é escolhida no Financeiro, pela unidade, ao completar o cadastro do
projeto (ADR 0031, 04/12). Saem `companies.connectCompany` (Cadastros → Empresas, "Empresa no P+
Connect") e `project_refs.company` (o espelho). O downgrade devolve as colunas vazias.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c3e5a7b9d1f4"
down_revision: str | Sequence[str] | None = "e8b0c2d4f6a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("project_refs", "company")
    op.drop_index("uq_companies_connect_company", table_name="companies")
    op.drop_column("companies", "connectCompany")


def downgrade() -> None:
    op.add_column("companies", sa.Column("connectCompany", sa.String(20)))
    op.create_index(
        "uq_companies_connect_company",
        "companies",
        ["connectCompany"],
        unique=True,
        postgresql_where=sa.text('"connectCompany" IS NOT NULL'),
        sqlite_where=sa.text('"connectCompany" IS NOT NULL'),
    )
    op.add_column("project_refs", sa.Column("company", sa.String(20)))
