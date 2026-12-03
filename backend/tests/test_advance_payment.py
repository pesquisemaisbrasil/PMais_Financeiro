# ruff: noqa: F811  (as fixtures importadas de test_receipts são reusadas pelo nome)
"""Fase 1 da integração: o adiantamento pago na mesma baixa das entrevistas (Q63; decisões do
Bruno de 03/12: na mesma fila do Pix, pela data). O Connect é sempre simulado."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from models.connect_payable_item import ConnectPayableItem
from models.project_ref import ProjectRef
from models.user import User
from schemas.connect_contract import BalanceRow
from services import connect_sync
from services.auth import create_access_token
from services.connect_gateway import ConnectAdvance
from tests.fakes import FakeConnect
from tests.test_receipts import (  # noqa: F401
    IN_PROJECT,
    add_items,
    base,
    connect,
    detail,
    open_batch,
    pdf,
    project,
    send,
    text,
)


@pytest.fixture
def auth(make_user: Callable[..., User]) -> dict[str, str]:
    # sem MFA cadastrado: o código do autenticador tem teste próprio
    return {"Authorization": f"Bearer {create_access_token(make_user(mfa=False).id, via_sso=True)}"}


def advance(
    number: int,
    amount: str,
    launched: datetime = datetime(2025, 12, 20, tzinfo=UTC),
    status: str = "to_pay",
    updated: datetime = datetime(2026, 1, 1, tzinfo=UTC),
) -> ConnectAdvance:
    return ConnectAdvance(
        advance_id=number,
        interviewer_id=87,
        project_id=12,
        amount=Decimal(amount),
        launched_at=launched,
        due_on=date(2026, 2, 10),
        status=status,
        paid_on=date(2026, 1, 5) if status == "paid" else None,
        updated_at=updated,
    )


def pay(
    client: TestClient, project: ProjectRef, auth: dict[str, str], *amounts: str
) -> tuple[int, Any]:
    batch = open_batch(client, project, auth)
    send(
        client,
        project,
        auth,
        batch,
        pdf(
            *(
                text(IN_PROJECT, amount, f"E{n}", day=f"0{n}/02/2026")
                for n, amount in enumerate(amounts, start=1)
            )
        ),
    )
    response = client.post(f"{base(project)}/{batch}/confirm", json={}, headers=auth)
    return batch, response


def test_a_pix_of_the_advance_pays_it_and_the_next_one_pays_the_interviews(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    auth: dict[str, str],
    connect: FakeConnect,
) -> None:
    add_items(db_session, project, "40.00", "40.00")  # lançadas em janeiro
    connect.advances = [advance(31, "105.00")]  # lançado em dezembro: vem antes na fila
    _, response = pay(client, project, auth, "105,00", "80,00")
    assert response.status_code == 200, response.text
    assert response.json()["paidReceipts"] == 2
    # um pedido por Pix: o primeiro só com o adiantamento, o segundo só com as entrevistas
    assert [(o.amount, o.advance_ids, o.interview_ids) for o in connect.orders] == [
        (Decimal("105.00"), [31], []),
        (Decimal("80.00"), [], [5001, 5002]),
    ]
    paid = {
        (row.kind, row.connect_advance_id or row.connect_interview_id): row.status
        for row in db_session.query(ConnectPayableItem)
    }
    assert paid == {
        ("adiantamento", 31): "pago",
        ("entrevista", 5001): "pago",
        ("entrevista", 5002): "pago",
    }


def test_one_pix_pays_the_advance_and_an_interview_together(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    auth: dict[str, str],
    connect: FakeConnect,
) -> None:
    add_items(db_session, project, "40.00", "40.00")
    connect.advances = [advance(31, "105.00")]
    _, response = pay(client, project, auth, "145,00")
    assert response.status_code == 200, response.text
    assert [(o.advance_ids, o.interview_ids) for o in connect.orders] == [([31], [5001])]


def test_a_pix_of_only_the_interviews_with_an_older_advance_open_goes_to_review(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    auth: dict[str, str],
    connect: FakeConnect,
) -> None:
    add_items(db_session, project, "40.00", "40.00")
    connect.advances = [advance(31, "105.00")]
    batch, response = pay(client, project, auth, "80,00")
    assert response.status_code == 200, response.text
    assert response.json()["paidReceipts"] == 0
    assert connect.orders == []
    assert [r["reconcileStatus"] for r in detail(client, project, auth, batch)["receipts"]] == [
        "nao_fecha"
    ]


def test_on_the_same_day_the_advance_comes_before_the_interview(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    auth: dict[str, str],
    connect: FakeConnect,
) -> None:
    add_items(db_session, project, "40.00")  # lançada em 01/01/2026, entrevista 5001
    # número maior que o da entrevista: só a regra (não o número) põe o adiantamento na frente
    connect.advances = [advance(9001, "30.00", launched=datetime(2026, 1, 1, tzinfo=UTC))]
    _, response = pay(client, project, auth, "30,00")
    assert response.status_code == 200, response.text
    assert [(o.advance_ids, o.interview_ids) for o in connect.orders] == [([9001], [])]


def test_the_mirror_keeps_what_is_newer_and_what_the_finance_already_paid(
    db_session: Session, project: ProjectRef
) -> None:
    connect_sync.apply_advance(db_session, project, advance(31, "105.00"))
    db_session.flush()
    row = db_session.query(ConnectPayableItem).one()
    assert (row.kind, row.connect_advance_id, row.connect_interview_id, row.status) == (
        "adiantamento",
        31,
        None,
        "a_pagar",
    )
    # leitura mais velha não desfaz a mais nova
    connect_sync.apply_advance(
        db_session, project, advance(31, "999.00", updated=datetime(2025, 1, 1, tzinfo=UTC))
    )
    assert row.amount == Decimal("105.00")
    # pago aqui e ainda "a pagar" no Connect: continua pago
    row.status = "pago"
    later = datetime(2026, 1, 2, tzinfo=UTC)
    connect_sync.apply_advance(db_session, project, advance(31, "105.00", updated=later))
    assert row.status == "pago"
    # situação que o Financeiro não conhece: não paga
    connect_sync.apply_advance(
        db_session,
        project,
        advance(32, "50.00", status="estranha", updated=later),
    )
    db_session.flush()
    other = db_session.query(ConnectPayableItem).filter_by(connect_advance_id=32).one()
    assert other.status == "cancelado"


def test_an_advance_removed_in_the_connect_leaves_the_queue(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    auth: dict[str, str],
    connect: FakeConnect,
) -> None:
    add_items(db_session, project, "40.00", "40.00")
    connect_sync.apply_advance(db_session, project, advance(31, "105.00"))
    db_session.commit()
    connect.advances = []  # apagado no Connect: some da lista, que vem inteira
    _, response = pay(client, project, auth, "80,00")
    assert response.status_code == 200, response.text
    assert [(o.advance_ids, o.interview_ids) for o in connect.orders] == [([], [5001, 5002])]
    row = db_session.query(ConnectPayableItem).filter_by(connect_advance_id=31).one()
    db_session.refresh(row)
    assert row.status == "cancelado"


def test_an_advance_reserved_to_a_pix_stays_even_if_it_leaves_the_list(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    auth: dict[str, str],
    connect: FakeConnect,
) -> None:
    add_items(db_session, project, "40.00")
    connect.advances = [advance(31, "105.00")]
    connect.refuse = "already_paid"  # a baixa fica recusada e o Pix segura a reserva
    pay(client, project, auth, "105,00")
    connect.advances = []
    connect_sync.sync_items(db_session, connect, project, {87})
    row = db_session.query(ConnectPayableItem).filter_by(connect_advance_id=31).one()
    db_session.refresh(row)
    assert row.status == "a_pagar"


def test_the_window_shows_the_balance_of_each_person_from_the_connect(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    auth: dict[str, str],
    connect: FakeConnect,
) -> None:
    add_items(db_session, project, "40.00")
    connect.names = {87: "Maria Exemplo"}
    connect.balance_rows = [
        BalanceRow(
            interviewerId=87,
            earned=Decimal("200.00"),
            paid=Decimal("0.00"),
            advancedValue=Decimal("300.00"),
            netPayable=Decimal("0.00"),
            negativeBalance=True,
            negativeValue=Decimal("100.00"),
            advanceToPay=Decimal("300.00"),
        ),
        # quem não está no envio não aparece
        BalanceRow(
            interviewerId=91,
            earned=Decimal("50.00"),
            paid=Decimal("0"),
            netPayable=Decimal("50.00"),
        ),
    ]
    batch = open_batch(client, project, auth)
    send(client, project, auth, batch, pdf(text(IN_PROJECT, "40,00", "E1")))
    assert detail(client, project, auth, batch)["balances"] == [
        {
            "interviewerId": 87,
            "name": "Maria Exemplo",
            "earned": "200.00",
            "paid": "0.00",
            "advanced": "300.00",
            "netPayable": "0.00",
            "advanceToPay": "300.00",
            # Connect sem o campo novo: a soma das duas partes
            "totalToPay": "300.00",
            "negativeValue": "100.00",
        }
    ]
    # o Connect que já manda o total: vale o dele, não a soma
    connect.balance_rows[0] = connect.balance_rows[0].model_copy(
        update={"totalToPay": Decimal("250.00")}
    )
    assert detail(client, project, auth, batch)["balances"][0]["totalToPay"] == "250.00"
    # o Connect fora do ar não derruba a tela: só o saldo fica indisponível
    connect.down = True
    body = detail(client, project, auth, batch)
    assert (body["balances"], len(body["receipts"])) == (None, 1)
