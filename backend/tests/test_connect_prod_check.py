"""`make conferir-connect`: a conferência do Connect de verdade só lê, confere o contrato e não
mostra dado pessoal (services/connect_prod_check.py)."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.orm import Session

from models.reference import Project
from services.connect_gateway import ConnectWritesOff, PaymentOrder
from services.connect_http import HttpConnect
from services.connect_prod_check import READ_SCOPES, ProdCheck
from tests.test_connect_http import BASE, SECRET, FakeResponse, FakeSession, token
from tests.test_contract_v1 import _load

PROJECT = "/integrations/v1/projects/12"


@pytest.fixture
def session() -> FakeSession:
    fake = FakeSession()
    fake.add("POST /oauth/token", token())
    fake.add(
        "GET /integrations/v1/projects", FakeResponse(200, _load("projects.get.response.200.json"))
    )
    fake.add(
        "GET /integrations/v1/payables", FakeResponse(200, _load("payables.get.response.200.json"))
    )
    for route, example in (
        ("advances", "projects-advances.get.response.200.json"),
        ("balances", "projects-balances.get.response.200.json"),
        ("budget", "projects-budget.get.response.200.json"),
        ("fiscal-status", "projects-fiscal-status.get.response.200.json"),
    ):
        fake.add(f"GET {PROJECT}/{route}", FakeResponse(200, _load(example)))
    fake.add(
        "GET /integrations/v1/events", FakeResponse(200, _load("events.get.response.200.json"))
    )
    return fake


def check(session: FakeSession, db: Session | None = None) -> ProdCheck:
    connect = HttpConnect(
        BASE, "financeiro-teste", SECRET, session=session, scope=READ_SCOPES, writes_enabled=False
    )
    return ProdCheck(connect, db)


def _texts(lines: list[Any]) -> str:
    return "\n".join(line.text for line in lines)


def test_it_only_reads_and_asks_for_a_read_only_token(session: FakeSession) -> None:
    done = check(session)
    lines = done.run()
    assert not done.failed, _texts(lines)
    methods = {(c["method"], c["path"]) for c in session.calls}
    assert all(method == "GET" for method, path in methods if path != "/oauth/token")
    token_call = next(c for c in session.calls if c["path"] == "/oauth/token")
    assert token_call["data"]["scope"] == READ_SCOPES
    for scope in ("payments:write", "interviewers:pix:read", "pix:match", "payables:return"):
        assert scope not in token_call["data"]["scope"]
    # só o projeto em andamento mais recente entra na amostra (o 7 está encerrado)
    assert not any("/projects/7/" in c["path"] for c in session.calls)


def test_the_report_has_counts_and_sums_but_no_personal_data(session: FakeSession) -> None:
    text = _texts(check(session).run())
    assert "2 (active 1, finished 1)" in text
    assert "pesquisemais 1" in text
    # to_pay: R$ 20,00 da entrevista coberta em parte + R$ 150,00 da diária
    assert "2 itens a pagar (1 entrevistas, 1 diárias), R$ 170,00" in text
    assert "1 adiantamentos a pagar, R$ 105,00" in text
    assert "(1 com saldo negativo)" in text
    assert "orçamento R$ 12.000,00 com 2 itens" in text
    assert "(1 com nota pendente)" in text
    assert "o mais antigo guardado é o 9120" in text
    for personal in ("Maria", "João", "Cliente Exemplo", "Projeto Exemplo", "@exemplo.com"):
        assert personal not in text


def test_it_counts_which_connect_projects_already_exist_here(
    session: FakeSession, db_session: Session
) -> None:
    db_session.add(Project(code="12", title="Projeto do Connect"))
    db_session.commit()
    text = _texts(check(session, db_session).run())
    assert "0 projetos do Connect já ligados em Cadastros; 1 números coincidem" in text
    assert "empresas do Connect ligadas: nenhuma" in text
    assert db_session.query(Project).count() == 1  # nada gravado


def test_a_refused_token_stops_the_check_and_says_so(session: FakeSession) -> None:
    session.routes["POST /oauth/token"] = [FakeResponse(401, {"code": "invalid_client"})]
    done = check(session)
    lines = done.run()
    assert done.failed
    assert [line.ok for line in lines] == [False]
    assert lines[0].text.startswith("token de serviço: sem resposta válida do Connect")


def test_an_answer_out_of_the_contract_is_an_error_without_the_value(
    session: FakeSession,
) -> None:
    broken = _load("projects.get.response.200.json")
    broken["items"][0]["paymentTermDays"] = "Maria Exemplo"
    session.routes["GET /integrations/v1/projects"] = [FakeResponse(200, broken)]
    done = check(session)
    text = _texts(done.run())
    assert done.failed
    assert "projetos: sem resposta válida do Connect (paymentTermDays)" in text
    assert "Maria" not in text


def test_the_check_client_never_writes(session: FakeSession) -> None:
    connect = check(session).connect
    order = PaymentOrder(
        "fin-pay-1", "E" * 32, 87, 12, Decimal("40.00"), date(2026, 10, 15), [5531], 7
    )
    with pytest.raises(ConnectWritesOff):
        connect.create_payment(order)
    assert not any(c["method"] == "POST" and "payments" in c["path"] for c in session.calls)


def test_the_script_alone_loads_every_model() -> None:
    """Achado do teste local de 01/12: rodando sozinho (`make conferir-connect`), o script não
    carregava todos os modelos e o SQLAlchemy não achava o `User`. Nos testes o app já está
    carregado, então isto roda num processo separado."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1]
    code = (
        "import sys; sys.path.insert(0, '.'); import scripts.connect_prod_check; "
        "from sqlalchemy.orm import configure_mappers; configure_mappers(); print('ok')"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=backend,
        env={**os.environ},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().endswith("ok")
