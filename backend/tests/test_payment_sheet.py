# ruff: noqa: F811  (as fixtures importadas são reusadas pelo nome)
"""Planilha de pagamento da conta Do Connect (fase 3 da integração, spec pagamentos-a-pagar).

Uma linha por pessoa da conta sem baixa, com o valor da conta e a chave Pix completa pedida ao
Connect na hora: a planilha não fica guardada e a chave não vai para o log. O Connect é sempre
simulado."""

import io
import logging
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pyotp
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from main import app
from models.payable import Payable, PayableEvent
from models.reference import Project
from models.user import User
from services.auth import create_access_token
from services.connect_gateway import SheetPerson, get_connect
from tests.conftest import TOTP_SECRET
from tests.fakes import FakeConnect
from tests.test_connect_payroll import FIRST, advance, connect, item, payables, sync, world  # noqa: F401

ANA_KEY = "ana.exemplo@exemplo.com"
BRUNO_KEY = "+5511999990000"


def url(payable_id: int) -> str:
    return f"/payables/{payable_id}/payment-sheet"


def headers(make_user: Callable[..., User], email: str, mfa: bool = False) -> dict[str, str]:
    """Sem MFA, a pessoa entrou por Google ou Microsoft (o código não é pedido, Q20)."""
    user = make_user(email=email, mfa=mfa)
    return {"Authorization": f"Bearer {create_access_token(user.id, via_sso=not mfa)}"}


@pytest.fixture
def account(db_session: Session, world: dict[str, Any], connect: FakeConnect) -> Payable:
    """A conta Do Connect de 01/01: Ana com entrevistas e adiantamento (duas linhas, um Pix),
    Bruno com NF pendente e Carla, que tem saldo negativo no Connect."""
    connect.payables = [
        item(1, 87, "40.00"),
        item(2, 87, "40.00"),
        item(3, 91, "150.00"),
        item(4, 100, "30.00"),
    ]
    connect.advances = [advance(7, 87, "30.00")]
    sync(db_session, connect, incremental=False)
    connect.sheet = {
        87: SheetPerson(87, "Ana Exemplo", Decimal("110.00"), True, "email", ANA_KEY, None),
        # o Connect tem menos a pagar a Bruno no projeto: a linha pede conferência
        91: SheetPerson(91, "Bruno Exemplo", Decimal("100.00"), True, "phone", BRUNO_KEY, None),
        100: SheetPerson(100, "Carla Exemplo", Decimal("0.00"), False, None, None, None),
    }
    app.dependency_overrides[get_connect] = lambda: connect
    return payables(db_session)[FIRST]


def read(content: bytes) -> list[list[Any]]:
    sheet = load_workbook(io.BytesIO(content)).active
    assert sheet is not None
    return [[cell.value for cell in row] for row in sheet.iter_rows()]


def test_one_row_per_person_with_the_key_asked_now_and_nothing_kept(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    answer = client.post(url(account.id), json={}, headers=headers(make_user, "vivi@x.com"))
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-disposition"] == (
        'attachment; filename="pagamento-PRJ-12-2027-01-01.xlsx"'
    )
    assert answer.headers["cache-control"] == "no-store"
    rows = read(answer.content)
    assert rows[0][0].startswith("Planilha de pagamento · PRJ-12 Pesquisa de satisfação")
    assert rows[1] == [
        "Nome",
        "Tipo de chave Pix",
        "Chave Pix",
        "Valor a pagar (R$)",
        "Previsão de pagamento",
        "Projeto",
        "Atenção",
    ]
    body = [row[:4] + row[5:] for row in rows[2:]]
    assert body == [
        # Ana: as entrevistas e o adiantamento da conta num Pix só
        ["Ana Exemplo", "E-mail", ANA_KEY, Decimal("110"), "PRJ-12 Pesquisa de satisfação", None],
        [
            "Bruno Exemplo",
            "Celular",
            BRUNO_KEY,
            Decimal("150"),
            "PRJ-12 Pesquisa de satisfação",
            "O Connect tem R$ 100,00 a pagar a esta pessoa no projeto: confira antes de pagar; "
            "NF pendente",
        ],
        [
            "Carla Exemplo",
            None,
            None,
            Decimal("30"),
            "PRJ-12 Pesquisa de satisfação",
            "Saldo negativo no Connect: não pagar",
        ],
        ["Total", None, None, Decimal("290"), None, None],
    ]
    assert rows[2][4].date() == FIRST  # a data de pagamento da conta, como data do Excel
    # a chave pedida só das pessoas da conta, em nome de quem baixou
    assert connect.sheet_calls == [(12, [87, 91, 100], connect.sheet_calls[0][2], "Ana")]
    # o histórico da conta diz quem gerou; nada fica guardado nem vai para o log
    db_session.expire_all()
    events = [e.text for e in db_session.query(PayableEvent).filter_by(payable_id=account.id)]
    assert events[-1] == (
        "Gerou a planilha de pagamento: 3 pessoas, 2 chaves Pix do P+ Connect (a planilha não "
        "fica guardada)"
    )
    assert db_session.get(Payable, account.id).attachments == []  # type: ignore[union-attr]
    for secret in (ANA_KEY, BRUNO_KEY, "Ana Exemplo", "110,00", "150.00"):
        assert secret not in caplog.text


def test_a_name_that_looks_like_a_formula_stays_text(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    account: Payable,
) -> None:
    for line in account.items:
        if line.connect_interviewer_id == 87:
            line.name = "=1+1"
    project = db_session.query(Project).filter_by(connect_project_id=12).one()
    project.title = '=HYPERLINK("http://x")'
    db_session.commit()
    answer = client.post(url(account.id), json={}, headers=headers(make_user, "vivi@x.com"))
    sheet = load_workbook(io.BytesIO(answer.content)).active
    assert sheet is not None
    assert (sheet["A3"].value, sheet["A3"].data_type) == ("=1+1", "s")
    assert sheet["F3"].value == 'PRJ-12 =HYPERLINK("http://x")'
    assert sheet["F3"].data_type == "s"


def test_with_the_authenticator_the_code_is_asked_again(
    client: TestClient, make_user: Callable[..., User], connect: FakeConnect, account: Payable
) -> None:
    auth = headers(make_user, "mfa@x.com", mfa=True)
    missing = client.post(url(account.id), json={}, headers=auth)
    assert (missing.status_code, missing.json()["detail"]) == (
        401,
        "Código de verificação inválido",
    )
    assert connect.sheet_calls == []
    ok = client.post(url(account.id), json={"code": pyotp.TOTP(TOTP_SECRET).now()}, headers=auth)
    assert ok.status_code == 200, ok.text


def test_before_the_switch_no_key_leaves_the_connect(
    client: TestClient, make_user: Callable[..., User], connect: FakeConnect, account: Payable
) -> None:
    connect.writes_enabled = False
    answer = client.post(url(account.id), json={}, headers=headers(make_user, "vivi@x.com"))
    assert (answer.status_code, answer.json()["detail"]) == (
        409,
        "A planilha de pagamento com a chave Pix ainda não está ligada: ela liga no dia da "
        "virada, junto com a baixa pelo P+ Connect.",
    )
    assert connect.sheet_calls == []


def test_the_connect_down_or_the_daily_limit_say_so_in_plain_words(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
) -> None:
    auth = headers(make_user, "vivi@x.com")
    connect.sheet_limited = True
    limited = client.post(url(account.id), json={}, headers=auth)
    assert (limited.status_code, limited.json()["detail"]) == (
        429,
        "Limite diário de consultas de chave Pix atingido — fale com o administrador",
    )
    connect.down = True
    down = client.post(url(account.id), json={}, headers=auth)
    assert (down.status_code, down.json()["detail"]) == (
        503,
        "O P+ Connect não respondeu — tente de novo em alguns minutos",
    )
    # sem planilha, nada no histórico
    db_session.expire_all()
    texts = [e.text for e in db_session.query(PayableEvent).filter_by(payable_id=account.id)]
    assert not any("planilha de pagamento" in text for text in texts)


def test_only_an_open_connect_account_with_someone_to_pay_has_a_sheet(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
) -> None:
    auth = headers(make_user, "vivi@x.com")
    assert client.post(url(999999), json={}, headers=auth).status_code == 404
    account.origin = "manual"
    db_session.commit()
    manual = client.post(url(account.id), json={}, headers=auth)
    assert (manual.status_code, manual.json()["detail"]) == (
        409,
        "Só a conta Do Connect tem planilha de pagamento",
    )
    account.origin = "connect"
    for line in account.items:
        line.paidOn = FIRST
    db_session.commit()
    paid = client.post(url(account.id), json={}, headers=auth)
    assert (paid.status_code, paid.json()["detail"]) == (
        409,
        "Ninguém a pagar nesta conta: as pessoas dela já têm baixa",
    )
    assert connect.sheet_calls == []


def test_a_restricted_account_does_not_download_the_sheet(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    world: dict[str, Any],
    connect: FakeConnect,
    account: Payable,
) -> None:
    user = make_user(email="restrita@x.com", mfa=False)
    user.companyAccessText = str(world["company"].id)
    db_session.commit()
    auth = {"Authorization": f"Bearer {create_access_token(user.id, via_sso=True)}"}
    refused = client.post(url(account.id), json={}, headers=auth)
    assert refused.status_code == 403
    assert "todas as empresas" in refused.json()["detail"]
    assert connect.sheet_calls == []
