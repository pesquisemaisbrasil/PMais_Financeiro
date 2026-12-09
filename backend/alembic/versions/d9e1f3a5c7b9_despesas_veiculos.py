"""grupo Despesas Veículos no plano de contas (Bruno, 09/12)

Revision ID: d9e1f3a5c7b9
Revises: e3f5a7c9b1d4
Create Date: 2026-12-09 13:00:00.000000

O plano de contas ganha o grupo "Despesas Veículos", com as contas IPVA, Licenciamento e Multas.
O IPVA do sistema antigo ("Imposto - IPVA") sai de "Despesas Administrativas - Impostos" e entra no
grupo novo com o mesmo id e o mesmo nome: as contas lançadas nele vão junto, e a importação do
relatório do sistema antigo, que acha a conta pelo nome, continua achando. As outras duas contas
são novas. O grupo fica na linha "Despesas administrativas" do DRE: o IPVA não é imposto sobre
vendas (F3), e a Vivi confere em Cadastros.

Só no plano de contas que veio do sistema antigo (o banco local e o do servidor): um banco sem
ele (testes, demonstração) fica como está. Se o grupo já existe com esse nome, ele é usado, e
nenhuma conta se repete. O downgrade devolve o IPVA a Impostos (013.012, ou o próximo código livre
do 013) e tira Licenciamento, Multas e o grupo só se nada os usa: o que já tem lançamento fica. Ele
não distingue o que o upgrade criou do que a pessoa já tinha criado com esses nomes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from alembic import op

revision: str = "d9e1f3a5c7b9"
down_revision: str | Sequence[str] | None = "e3f5a7c9b1d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GROUP = "Despesas Veículos"
DRE_LINE = "administrativas"
# o IPVA do sistema antigo muda de grupo com o nome de lá; sem ele, nasce um "IPVA"
IPVA_NAMES = ("imposto - ipva", "ipva")
NEW_ACCOUNTS = ("Licenciamento", "Multas")
# o plano de contas do sistema antigo está no banco
OLD_SYSTEM = (
    "SELECT 1 FROM expense_category_groups "
    "WHERE code = '013' AND lower(name) LIKE 'despesas administrativas%'"
)


def _next_group_code(bind: Connection) -> str:
    """O primeiro código de 3 dígitos livre depois do 014 (o 020 e o 9999 já existem)."""
    taken = {row[0] for row in bind.execute(sa.text("SELECT code FROM expense_category_groups"))}
    return next(f"{n:03d}" for n in range(15, 1000) if f"{n:03d}" not in taken)


def _next_account_code(bind: Connection, group_id: int, group_code: str) -> str:
    taken = {
        row[0]
        for row in bind.execute(
            sa.text("SELECT code FROM expense_categories WHERE group_id = :group"),
            {"group": group_id},
        )
    }
    return next(
        f"{group_code}.{n:03d}" for n in range(1, 1000) if f"{group_code}.{n:03d}" not in taken
    )


def upgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text(OLD_SYSTEM)).first() is None:
        return
    found = bind.execute(
        sa.text("SELECT id, code FROM expense_category_groups WHERE lower(name) = lower(:name)"),
        {"name": GROUP},
    ).first()
    if found is None:
        code = _next_group_code(bind)
        bind.execute(
            sa.text(
                'INSERT INTO expense_category_groups (code, name, "dreLine", active) '
                "VALUES (:code, :name, :line, true)"
            ),
            {"code": code, "name": GROUP, "line": DRE_LINE},
        )
        found = bind.execute(
            sa.text("SELECT id, code FROM expense_category_groups WHERE code = :code"),
            {"code": code},
        ).one()
    group_id, group_code = int(found[0]), str(found[1])

    def present() -> set[str]:
        rows = bind.execute(
            sa.text("SELECT lower(name) FROM expense_categories WHERE group_id = :group"),
            {"group": group_id},
        )
        return {row[0] for row in rows}

    def create(name: str) -> None:
        bind.execute(
            sa.text(
                "INSERT INTO expense_categories (code, group_id, name, kind, active) "
                "VALUES (:code, :group, :name, 'despesa', true)"
            ),
            {
                "code": _next_account_code(bind, group_id, group_code),
                "group": group_id,
                "name": name,
            },
        )

    if not present() & set(IPVA_NAMES):
        old = bind.execute(
            sa.text(
                "SELECT id FROM expense_categories WHERE kind = 'despesa' AND lower(name) IN "
                "(:a, :b) AND (group_id IS NULL OR group_id <> :group) ORDER BY id"
            ),
            {"a": IPVA_NAMES[0], "b": IPVA_NAMES[1], "group": group_id},
        ).first()
        if old is None:
            create("IPVA")
        else:
            bind.execute(
                sa.text(
                    "UPDATE expense_categories SET group_id = :group, code = :code WHERE id = :id"
                ),
                {
                    "group": group_id,
                    "code": _next_account_code(bind, group_id, group_code),
                    "id": old[0],
                },
            )
    for name in NEW_ACCOUNTS:
        if name.lower() not in present():
            create(name)


def _delete_if_unused(bind: Connection, statement: str, params: dict[str, object]) -> None:
    # a chave estrangeira recusa o que está em uso, e o ponto de salvamento desfaz só essa tentativa
    nested = bind.begin_nested()
    try:
        bind.execute(sa.text(statement), params)
        nested.commit()
    except IntegrityError:
        nested.rollback()


def downgrade() -> None:
    bind = op.get_bind()
    found = bind.execute(
        sa.text("SELECT id FROM expense_category_groups WHERE lower(name) = lower(:name)"),
        {"name": GROUP},
    ).first()
    if found is None:
        return
    group_id = int(found[0])
    taxes = bind.execute(
        sa.text("SELECT id, code FROM expense_category_groups WHERE code = '013'")
    ).first()
    ipva = bind.execute(
        sa.text(
            "SELECT id FROM expense_categories WHERE group_id = :group AND lower(name) IN (:a, :b)"
        ),
        {"group": group_id, "a": IPVA_NAMES[0], "b": IPVA_NAMES[1]},
    ).first()
    if taxes is not None and ipva is not None:
        taken = bind.execute(
            sa.text(
                "SELECT 1 FROM expense_categories WHERE group_id = :taxes AND code = '013.012'"
            ),
            {"taxes": taxes[0]},
        ).first()
        code = "013.012" if taken is None else _next_account_code(bind, int(taxes[0]), "013")
        bind.execute(
            sa.text("UPDATE expense_categories SET group_id = :taxes, code = :code WHERE id = :id"),
            {"taxes": taxes[0], "code": code, "id": ipva[0]},
        )
    for name in NEW_ACCOUNTS:
        _delete_if_unused(
            bind,
            "DELETE FROM expense_categories WHERE group_id = :group AND name = :name",
            {"group": group_id, "name": name},
        )
    left = bind.execute(
        sa.text("SELECT 1 FROM expense_categories WHERE group_id = :group"), {"group": group_id}
    ).first()
    if left is None:
        _delete_if_unused(
            bind, "DELETE FROM expense_category_groups WHERE id = :group", {"group": group_id}
        )
