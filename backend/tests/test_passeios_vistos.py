"""Passeio só para quem é novo (Bruno, 09/12/2026): o "já vi" fica no usuário, no servidor."""

import importlib.util
from collections.abc import Callable
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from models.user import User
from services.auth import MAX_TOURS_SEEN, create_access_token

VERSION = Path(__file__).parents[1] / "alembic" / "versions" / "f2a4c6e8b0d3_passeios_vistos.py"


def _headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def test_new_user_has_seen_no_tour(client: TestClient, make_user: Callable[..., User]) -> None:
    user = make_user()
    assert client.get("/auth/me", headers=_headers(user)).json()["toursSeen"] == []


def test_mark_tour_seen_keeps_each_once(
    client: TestClient, make_user: Callable[..., User], db_session: Session
) -> None:
    user = make_user()
    for tour in ("geral", "/contas-a-pagar", "geral", "/relatorios/projeto"):
        response = client.post("/auth/me/tours", headers=_headers(user), json={"tour": tour})
        assert response.status_code == 200
    assert response.json()["toursSeen"] == ["geral", "/contas-a-pagar", "/relatorios/projeto"]
    db_session.refresh(user)
    assert user.toursSeenText == "geral,/contas-a-pagar,/relatorios/projeto"
    # vale em qualquer computador: vem junto da pessoa
    assert client.get("/auth/me", headers=_headers(user)).json()["toursSeen"][0] == "geral"


def test_user_who_saw_all_stays_with_all(
    client: TestClient, make_user: Callable[..., User], db_session: Session
) -> None:
    user = make_user()
    user.toursSeenText = "*"
    db_session.commit()
    response = client.post("/auth/me/tours", headers=_headers(user), json={"tour": "/acessos"})
    assert response.json()["toursSeen"] == ["*"]


def test_mark_tour_seen_denied_cases(
    client: TestClient, make_user: Callable[..., User], db_session: Session
) -> None:
    assert client.post("/auth/me/tours", json={"tour": "geral"}).status_code == 401
    user = make_user()
    for bad in ("*", "", "contas", "/Contas", "/a,b", "/a b", "/" + "a" * 60, "/a//b"):
        response = client.post("/auth/me/tours", headers=_headers(user), json={"tour": bad})
        assert response.status_code == 422, bad
    user.toursSeenText = ",".join(f"/t{n}" for n in range(MAX_TOURS_SEEN))
    db_session.commit()
    full = client.post("/auth/me/tours", headers=_headers(user), json={"tour": "/outra"})
    assert full.status_code == 409
    assert full.json()["detail"] == "Não foi possível guardar o passeio como visto."


def test_migration_marks_who_already_signed_in_as_seen_all() -> None:
    spec = importlib.util.spec_from_file_location("passeios_vistos", VERSION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(
            sa.text('CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, "lastSignedInAt" TEXT)')
        )
        # a Vivi já entrou; a Fulana foi cadastrada e ainda não entrou: ela é nova
        conn.execute(
            sa.text(
                'INSERT INTO users (id, name, "lastSignedInAt") VALUES '
                "(1, 'Vivi', '2026-12-08 10:00:00'), (3, 'Fulana', NULL)"
            )
        )
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        conn.execute(sa.text("INSERT INTO users (id, name) VALUES (2, 'Nova')"))
        rows = conn.execute(sa.text('SELECT id, "toursSeen" FROM users ORDER BY id')).all()
        assert [tuple(row) for row in rows] == [(1, "*"), (2, ""), (3, "")]
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
        columns = [c["name"] for c in sa.inspect(conn).get_columns("users")]
        assert "toursSeen" not in columns
