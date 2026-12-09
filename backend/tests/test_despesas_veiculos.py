"""O grupo Despesas Veículos no plano de contas (Bruno, 09/12/2026): IPVA, Licenciamento e Multas.
O IPVA do sistema antigo muda de grupo com o mesmo id; banco sem o plano antigo fica como está."""

import importlib.util
from pathlib import Path
from types import ModuleType

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.engine import Connection

VERSION = Path(__file__).parents[1] / "alembic" / "versions" / "d9e1f3a5c7b9_despesas_veiculos.py"
TABLES = (
    "CREATE TABLE expense_category_groups (id INTEGER PRIMARY KEY, code TEXT, name TEXT, "
    '"dreLine" TEXT, active BOOLEAN)',
    "CREATE TABLE expense_categories (id INTEGER PRIMARY KEY, code TEXT, group_id INTEGER, "
    'name TEXT, kind TEXT, "dreLine" TEXT, active BOOLEAN)',
    # os índices únicos do modelo (models/reference.py)
    "CREATE UNIQUE INDEX uq_groups_code ON expense_category_groups (code)",
    "CREATE UNIQUE INDEX uq_expense_categories_code_root ON expense_categories (code) "
    "WHERE group_id IS NULL",
    "CREATE UNIQUE INDEX uq_expense_categories_code_group ON expense_categories (group_id, code) "
    "WHERE group_id IS NOT NULL",
)
OLD_PLAN = (
    'INSERT INTO expense_category_groups (id, code, name, "dreLine", active) VALUES '
    "(12, '012', 'Despesas Administrativas - Bancárias', 'bancarias', true), "
    "(13, '013', 'Despesas Administrativas - Impostos', 'impostos', true), "
    "(14, '014', 'Despesas Administrativas - Variáveis', 'administrativas', true), "
    "(15, '020', 'Outras Receitas E Entradas', 'outras_receitas', true)",
    "INSERT INTO expense_categories (id, code, group_id, name, kind, active) VALUES "
    "(205, '012.007', 12, 'Juros/ Multas - Pagamentos em Atraso', 'despesa', true), "
    "(220, '013.011', 13, 'Imposto - IPTU', 'despesa', true), "
    "(221, '013.012', 13, 'Imposto - IPVA', 'despesa', true)",
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("despesas_veiculos", VERSION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def _run(conn: Connection, times: int = 1) -> None:
    migration = _migration()
    for _ in range(times):
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()


def _groups(conn: Connection) -> list[tuple]:
    return list(
        conn.execute(
            sa.text('SELECT code, name, "dreLine" FROM expense_category_groups ORDER BY code')
        ).all()
    )


def _accounts(conn: Connection) -> list[tuple]:
    return list(
        conn.execute(
            sa.text(
                "SELECT c.id, c.code, g.code, c.name, c.kind FROM expense_categories c "
                "JOIN expense_category_groups g ON g.id = c.group_id ORDER BY g.code, c.code"
            )
        ).all()
    )


def test_the_group_takes_the_old_ipva_and_gets_licenciamento_and_multas() -> None:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for statement in (*TABLES, *OLD_PLAN):
            conn.execute(sa.text(statement))
        # de novo não repete nada
        _run(conn, times=2)
        assert ("015", "Despesas Veículos", "administrativas") in _groups(conn)
        accounts = _accounts(conn)
    new_group = [a for a in accounts if a[2] == "015"]
    assert [(a[1], a[3], a[4]) for a in new_group] == [
        ("015.001", "Imposto - IPVA", "despesa"),
        ("015.002", "Licenciamento", "despesa"),
        ("015.003", "Multas", "despesa"),
    ]
    # o IPVA é a mesma conta, com o nome do sistema antigo (o que foi lançado nele vai junto, e a
    # importação do relatório de lá continua achando) e saiu de Impostos
    assert new_group[0][0] == 221
    assert [a[3] for a in accounts if a[2] == "013"] == ["Imposto - IPTU"]
    # os juros e multas de atraso do banco não são multas de veículo: ficam onde estão
    assert (205, "012.007", "012", "Juros/ Multas - Pagamentos em Atraso", "despesa") in accounts


def test_an_existing_group_is_used_and_a_taken_code_is_skipped() -> None:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for statement in (*TABLES, *OLD_PLAN):
            conn.execute(sa.text(statement))
        conn.execute(
            sa.text(
                'INSERT INTO expense_category_groups (id, code, name, "dreLine", active) VALUES '
                "(30, '015', 'Despesas Veículos', NULL, true)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO expense_categories (id, code, group_id, name, kind, active) VALUES "
                "(300, '015.001', 30, 'Multas', 'despesa', true)"
            )
        )
        _run(conn)
        groups = _groups(conn)
        accounts = _accounts(conn)
    # o grupo que a pessoa já criou fica como ela deixou (a linha do DRE também)
    assert [g for g in groups if g[1] == "Despesas Veículos"] == [
        ("015", "Despesas Veículos", None)
    ]
    new_group = [a for a in accounts if a[2] == "015"]
    assert [(a[1], a[3]) for a in new_group] == [
        ("015.001", "Multas"),
        ("015.002", "Imposto - IPVA"),
        ("015.003", "Licenciamento"),
    ]
    # a Multas que já estava fica a mesma, e o IPVA é o do sistema antigo
    assert [a[0] for a in new_group[:2]] == [300, 221]


def test_the_next_free_code_is_used_when_015_is_taken() -> None:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for statement in (*TABLES, *OLD_PLAN):
            conn.execute(sa.text(statement))
        conn.execute(
            sa.text(
                'INSERT INTO expense_category_groups (id, code, name, "dreLine", active) VALUES '
                "(31, '015', 'Outro grupo', 'administrativas', true)"
            )
        )
        _run(conn)
        assert ("016", "Despesas Veículos", "administrativas") in _groups(conn)
        assert [a[1] for a in _accounts(conn) if a[2] == "016"] == ["016.001", "016.002", "016.003"]


def test_a_database_without_the_old_chart_of_accounts_stays_as_it_is() -> None:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for statement in TABLES:
            conn.execute(sa.text(statement))
        _run(conn)
        assert _groups(conn) == []
        assert conn.execute(sa.text("SELECT count(*) FROM expense_categories")).scalar() == 0


def test_the_downgrade_puts_ipva_back_and_keeps_what_is_in_use() -> None:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("PRAGMA foreign_keys = ON"))
        for statement in (
            TABLES[0],
            TABLES[1].replace(
                "group_id INTEGER,",
                "group_id INTEGER REFERENCES expense_category_groups (id),",
            ),
            "CREATE TABLE payables (id INTEGER PRIMARY KEY, "
            "category_id INTEGER REFERENCES expense_categories (id))",
            *TABLES[2:],
            *OLD_PLAN,
        ):
            conn.execute(sa.text(statement))
        migration = _migration()
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        multas = conn.execute(
            sa.text("SELECT id FROM expense_categories WHERE name = 'Multas'")
        ).scalar()
        conn.execute(sa.text("INSERT INTO payables (category_id) VALUES (:id)"), {"id": multas})
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
        accounts = _accounts(conn)
        groups = _groups(conn)
    # o IPVA volta a Impostos com o nome e o código de antes; Licenciamento sai
    assert (221, "013.012", "013", "Imposto - IPVA", "despesa") in accounts
    assert "Licenciamento" not in [a[3] for a in accounts]
    # Multas tem uma conta lançada: fica, e o grupo com ela
    assert [(a[2], a[3]) for a in accounts if a[3] == "Multas"] == [("015", "Multas")]
    assert ("015", "Despesas Veículos", "administrativas") in groups


def test_without_the_old_ipva_the_group_gets_a_new_one() -> None:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for statement in (*TABLES, *OLD_PLAN):
            conn.execute(sa.text(statement))
        conn.execute(sa.text("DELETE FROM expense_categories WHERE id = 221"))
        _run(conn)
        names = [(a[1], a[3]) for a in _accounts(conn) if a[2] == "015"]
    assert names == [("015.001", "IPVA"), ("015.002", "Licenciamento"), ("015.003", "Multas")]


def test_the_downgrade_takes_the_next_free_code_when_013_012_is_taken() -> None:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for statement in (*TABLES, *OLD_PLAN):
            conn.execute(sa.text(statement))
        migration = _migration()
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        # alguém cadastrou outra conta no 013.012 depois do upgrade
        conn.execute(
            sa.text(
                "INSERT INTO expense_categories (id, code, group_id, name, kind, active) VALUES "
                "(400, '013.012', 13, 'Imposto - Taxa do lixo', 'despesa', true)"
            )
        )
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
        accounts = _accounts(conn)
    ipva = [a for a in accounts if a[0] == 221]
    assert ipva == [(221, "013.001", "013", "Imposto - IPVA", "despesa")]
    assert (400, "013.012", "013", "Imposto - Taxa do lixo", "despesa") in accounts
