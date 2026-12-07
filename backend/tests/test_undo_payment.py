# ruff: noqa: F811  (as fixtures importadas de outros testes são reusadas pelo nome)
"""Desfazer baixa pelo Connect (fase 4; Q4 decidida em 05/11, regra provisória da Q71 em 07/12).

O Connect é sempre o simulado (`tests/fakes.py`). Os comprovantes são texto fictício."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from api import connect_events as webhook
from api.reauth import NEEDS_AUTHENTICATOR
from core import dispatcher
from models.connect_payable_item import ConnectPayableItem
from models.notification import Notification
from models.payable import Payable, PayablePayment
from models.period_closing import PeriodClosing
from models.project_ref import ProjectRef
from models.receipt import PaymentReceipt, PaymentRequest, PaymentReversal, ReceiptAllocation
from models.reference import BankAccount, PaymentMethod
from models.user import User
from services import mfa, period_closing, reversals
from services import payable as payable_service
from services.auth import create_access_token
from tests.conftest import TOTP_SECRET
from tests.fakes import FakeConnect
from tests.test_confirmation import add_people, confirm, open_linked, payable_world  # noqa: F401
from tests.test_connect_events import SECRET, event, post, run
from tests.test_receipts import (  # noqa: F401
    IN_PROJECT,
    add_items,
    connect,
    pdf,
    project,
    send,
    text,
)

NOTE = "Pix casado com a pessoa errada"


def _headers(user: User) -> dict[str, str]:
    sso = user.mfaEnabledAt is None  # sem autenticador, só entra por Google ou Microsoft
    return {"Authorization": f"Bearer {create_access_token(user.id, via_sso=sso)}"}


@pytest.fixture(autouse=True)
def any_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cada código vale uma vez por janela de 30 s: aqui qualquer código vale, menos 000000. O
    código de verdade tem teste próprio (`test_who_has_mfa_must_type_the_code_to_undo`)."""

    def verify(db: Session, user: User, code: str) -> None:
        if code in ("", "000000"):
            raise mfa.InvalidMfaCode

    monkeypatch.setattr(mfa, "verify_code", verify)


@pytest.fixture
def admin(make_user: Callable[..., User]) -> User:
    return make_user(email="admin@pesquisemais.com.br", role="admin")


@pytest.fixture
def paid(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    admin: User,
    connect: FakeConnect,
    payable_world: dict[str, object],
) -> dict[str, Any]:
    """Conta Do Connect de 40 com duas linhas de 20 da pessoa 87, paga por dois Pix (E1 em 02/02 e
    E2 em 03/02) que o Connect aplicou."""
    payable: Payable = payable_world["payable"]  # type: ignore[assignment]
    account: BankAccount = payable_world["account"]  # type: ignore[assignment]
    method: PaymentMethod = payable_world["method"]  # type: ignore[assignment]
    lines = add_people(db_session, payable, (87, "20.00"), (87, "20.00"))
    add_items(db_session, project, "20.00", "20.00")
    auth = _headers(admin)
    batch = open_linked(client, project, auth, payable)
    send(
        client,
        project,
        auth,
        batch,
        pdf(
            text(IN_PROJECT, "20,00", "E1", day="02/02/2026"),
            text(IN_PROJECT, "20,00", "E2", day="03/02/2026"),
        ),
    )
    done = confirm(
        client,
        project,
        auth,
        batch,
        bankAccountId=account.id,
        paymentMethodId=method.id,
        code="123456",
    )
    assert done.status_code == 200 and done.json()["paidReceipts"] == 2, done.text
    requests = db_session.query(PaymentRequest).order_by(PaymentRequest.id).all()
    assert [r.status for r in requests] == ["aplicada", "aplicada"]
    return {
        "payable": payable,
        "account": account,
        "method": method,
        "lines": lines,
        "refs": [r.paymentRef for r in requests],
        "auth": auth,
        "batch": batch,
    }


def undo(client: TestClient, ref: str, auth: dict[str, str], **body: object) -> Any:
    return client.post(
        f"/finance/payments/{ref}/reversal",
        json={"note": NOTE, "code": "123456", **body},
        headers=auth,
    )


def _payments_rows(db: Session, payable: Payable) -> list[PayablePayment]:
    return (
        db.query(PayablePayment).filter_by(payable_id=payable.id).order_by(PayablePayment.id).all()
    )


def _payments(db: Session, payable: Payable) -> list[tuple[str, Decimal, date, int | None]]:
    rows = db.query(PayablePayment).filter_by(payable_id=payable.id).order_by(PayablePayment.id)
    return [(p.kind, p.amount, p.paidOn, p.reverses_id) for p in rows]


# ---- Desfazer ----


def test_a_wrong_match_is_undone_in_the_connect_and_here_and_the_pix_can_pay_again(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    connect: FakeConnect,
    admin: User,
    paid: dict[str, Any],
) -> None:
    payable: Payable = paid["payable"]
    first, second = paid["refs"]
    today = payable_service.today()

    response = undo(client, first, paid["auth"], reason="wrong_match")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "aplicada",
        "message": "Baixa desfeita no P+ Connect: as entrevistas voltaram a ficar a pagar",
    }
    # um pedido ao Connect, com a referência nova como Idempotency-Key e a nota limpa
    assert connect.reversals == [(first, "fin-rev-000001", "wrong_match", today, NOTE, admin.id)]
    requests = db_session.query(PaymentRequest).order_by(PaymentRequest.id).all()
    assert [r.status for r in requests] == ["desfeita", "aplicada"]
    receipts = db_session.query(PaymentReceipt).order_by(PaymentReceipt.id).all()
    assert [r.status for r in receipts] == ["desfeito", "pago"]
    allocations = db_session.query(ReceiptAllocation).order_by(ReceiptAllocation.id).all()
    assert [a.reversedAt is not None for a in allocations] == [True, False]
    items = db_session.query(ConnectPayableItem).order_by(ConnectPayableItem.id).all()
    assert [(i.status, i.paidOn) for i in items] == [("a_pagar", None), ("pago", date(2026, 2, 3))]
    # a baixa da conta vira estorno, com a data de hoje; a do E2 continua
    original = _payments(db_session, payable)
    assert original[:2] == [
        ("pagamento", Decimal("20.00"), date(2026, 2, 2), None),
        ("pagamento", Decimal("20.00"), date(2026, 2, 3), None),
    ]
    assert original[2][0] == "estorno" and original[2][2] == today
    # o Pix que sobrou paga só a primeira linha da pessoa
    first_line, second_line = paid["lines"]
    db_session.refresh(first_line)
    db_session.refresh(second_line)
    assert (first_line.paidOn, second_line.paidOn) == (date(2026, 2, 3), None)
    assert db_session.query(Notification).filter_by(type="reversal_applied").count() >= 1

    shown = client.get(f"/payables/{payable.id}", headers=paid["auth"]).json()
    by_tx = {p["transactionId"]: p for p in shown["payments"] if p["kind"] == "pagamento"}
    assert (by_tx["E1"]["connectRef"], by_tx["E1"]["connectStatus"]) == (first, "desfeita")
    assert (by_tx["E1"]["reversalStatus"], by_tx["E1"]["canUndo"]) == ("aplicada", False)
    assert (by_tx["E2"]["connectRef"], by_tx["E2"]["canUndo"]) == (second, True)
    assert Decimal(str(shown["paid"])) == Decimal("20.00")
    # o envio dos comprovantes mostra o Pix com a baixa desfeita (e não quebra)
    detail = client.get(
        f"/projects/{project.id}/finance/receipt-batches/{paid['batch']}", headers=paid["auth"]
    )
    assert detail.status_code == 200, detail.text
    shown_receipts = sorted(detail.json()["receipts"], key=lambda r: r["page"])
    assert [(r["status"], r["payment"]) for r in shown_receipts] == [
        ("desfeito", "desfeita"),
        ("pago", "aplicada"),
    ]

    # o mesmo Pix pode pagar de novo (o ID ficou livre), e o item volta para a fila
    batch = open_linked(client, project, paid["auth"], payable)
    send(
        client, project, paid["auth"], batch, pdf(text(IN_PROJECT, "20,00", "E1", day="05/02/2026"))
    )
    again = confirm(
        client,
        project,
        paid["auth"],
        batch,
        bankAccountId=paid["account"].id,
        paymentMethodId=paid["method"].id,
        code="123456",
    )
    assert again.status_code == 200 and again.json()["paidReceipts"] == 1, again.text
    db_session.expire_all()
    assert [
        i.status for i in db_session.query(ConnectPayableItem).order_by(ConnectPayableItem.id)
    ] == [
        "pago",
        "pago",
    ]


def test_a_pix_returned_by_the_bank_becomes_a_returned_payment_on_the_day_it_came_back(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    first, _ = paid["refs"]

    response = undo(client, first, paid["auth"], reason="bank_reversal", reversedOn="2026-02-10")

    assert response.status_code == 200 and response.json()["status"] == "aplicada"
    assert connect.reversals[0][2:4] == ("bank_reversal", date(2026, 2, 10))
    returned = _payments(db_session, paid["payable"])[2]
    assert returned[0] == "devolucao" and returned[2] == date(2026, 2, 10)
    receipt = db_session.query(PaymentReceipt).order_by(PaymentReceipt.id).first()
    assert receipt is not None and receipt.status == "devolvido"


def test_a_pix_returned_by_the_bank_never_pays_again(
    client: TestClient,
    db_session: Session,
    project: ProjectRef,
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    """O dinheiro voltou: o mesmo comprovante enviado de novo é repetido, e o ID da transação
    continua usado (o `wrong_match` libera; o `bank_reversal`, não)."""
    undo(client, paid["refs"][0], paid["auth"], reason="bank_reversal", reversedOn="2026-02-10")

    batch = open_linked(client, project, paid["auth"], paid["payable"])
    send(
        client, project, paid["auth"], batch, pdf(text(IN_PROJECT, "20,00", "E1", day="02/02/2026"))
    )
    detail = client.get(
        f"/projects/{project.id}/finance/receipt-batches/{batch}", headers=paid["auth"]
    )

    assert [r["group"] for r in detail.json()["receipts"]] == ["duplicado"]
    assert payable_service._transaction_used(db_session, "E1")


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"reason": "bank_reversal"}, "Informe o dia em que o dinheiro voltou"),
        (
            {"reason": "bank_reversal", "reversedOn": "2026-02-01"},
            "A data precisa estar entre o dia do Pix e hoje",
        ),
        (
            {"reason": "bank_reversal", "reversedOn": "2099-01-01"},
            "A data precisa estar entre o dia do Pix e hoje",
        ),
        ({"reason": "wrong_match", "note": "   "}, "Conte em poucas palavras o que aconteceu"),
        (
            {"reason": "wrong_match", "note": "Era do CPF 529.982.247-25"},
            reversals.PERSONAL_NOTE,
        ),
        (
            # CNPJ é chave Pix (e dado pessoal do entrevistador MEI)
            {"reason": "wrong_match", "note": "Pix caiu na chave 12.345.678/0001-95"},
            reversals.PERSONAL_NOTE,
        ),
        (
            {"reason": "wrong_match", "note": "x" * 256},
            "A observação pode ter até 255 caracteres",
        ),
    ],
)
def test_a_bad_request_is_refused_before_anything_goes_to_the_connect(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    paid: dict[str, Any],
    body: dict[str, object],
    detail: str,
) -> None:
    response = undo(client, paid["refs"][0], paid["auth"], **body)

    assert (response.status_code, response.json()["detail"]) == (422, detail)
    assert connect.reversals == []
    assert db_session.query(PaymentReversal).count() == 0


def test_only_an_admin_with_the_authenticator_undoes(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    finance = make_user(email="fin@pesquisemais.com.br", role="financeiro")
    sso_admin = make_user(email="sso@pesquisemais.com.br", role="admin", mfa=False)
    ref = paid["refs"][0]

    refused = undo(client, ref, _headers(finance), reason="wrong_match")
    # o admin que entrou pelo Google sem autenticador: a exceção da Q20 é só da própria baixa
    no_authenticator = undo(client, ref, _headers(sso_admin), reason="wrong_match")
    anonymous = client.post(
        f"/finance/payments/{ref}/reversal", json={"reason": "wrong_match", "note": NOTE}
    )

    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        "Só um administrador desfaz uma baixa",
    )
    assert (no_authenticator.status_code, no_authenticator.json()["detail"]) == (
        403,
        NEEDS_AUTHENTICATOR,
    )
    assert anonymous.status_code == 401
    assert connect.reversals == []


def test_an_unknown_payment_is_404_and_one_not_applied_is_409(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    missing = undo(client, "fin-pay-999999", paid["auth"], reason="wrong_match")
    request = db_session.query(PaymentRequest).order_by(PaymentRequest.id).first()
    assert request is not None
    request.status = "recusada"
    db_session.commit()
    refused = undo(client, request.paymentRef, paid["auth"], reason="wrong_match")

    assert (missing.status_code, missing.json()["detail"]) == (404, "Baixa não encontrada")
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Só uma baixa que o Connect já aplicou pode ser desfeita",
    )
    assert connect.reversals == []


def test_with_the_writes_off_the_refusal_comes_before_the_authenticator_code(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    connect.writes_enabled = False
    with_mfa = make_user(email="mfa@pesquisemais.com.br", role="admin")
    headers = {"Authorization": f"Bearer {create_access_token(with_mfa.id)}"}

    response = undo(client, paid["refs"][0], headers, reason="wrong_match", code="000000")

    assert response.status_code == 409
    assert response.json()["detail"].startswith("Desfazer baixa pelo P+ Connect ainda não está")
    assert db_session.query(PaymentReversal).count() == 0


def test_who_has_mfa_must_type_the_code_to_undo(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    paid: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.undo()  # o código de verdade
    with_mfa = make_user(email="mfa@pesquisemais.com.br", role="admin")
    headers = {"Authorization": f"Bearer {create_access_token(with_mfa.id)}"}
    ref = paid["refs"][0]

    # o dado errado é recusado antes: o código não é gasto
    code = pyotp.TOTP(TOTP_SECRET).now()
    bad = undo(client, ref, headers, reason="wrong_match", note=" ", code=code)
    assert (bad.status_code, bad.json()["detail"]) == (422, reversals.NO_NOTE)
    wrong = undo(client, ref, headers, reason="wrong_match", code="000000")
    assert (wrong.status_code, wrong.json()["detail"]) == (422, "Código de verificação inválido")
    assert connect.reversals == []

    ok = undo(client, ref, headers, reason="wrong_match", code=code)
    assert ok.status_code == 200 and ok.json()["status"] == "aplicada"


def test_a_refusal_keeps_the_payment_warns_the_team_and_can_be_asked_again(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    ref = paid["refs"][0]
    connect.reverse_refuse = "not_found"

    refused = undo(client, ref, paid["auth"], reason="wrong_match")

    assert refused.json() == {"status": "recusada", "message": "O Connect não conhece essa baixa"}
    assert db_session.query(PaymentRequest).filter_by(paymentRef=ref).one().status == "aplicada"
    assert db_session.query(PaymentReceipt).order_by(PaymentReceipt.id).first().status == "pago"  # type: ignore[union-attr]
    assert [p[0] for p in _payments(db_session, paid["payable"])] == ["pagamento", "pagamento"]
    assert db_session.query(Notification).filter_by(type="reversal_refused").count() >= 1
    shown = client.get(f"/payables/{paid['payable'].id}", headers=paid["auth"]).json()
    e1 = next(p for p in shown["payments"] if p["transactionId"] == "E1")
    assert (e1["reversalStatus"], e1["canUndo"]) == ("recusada", True)
    assert e1["reversalMessage"] == "O Connect não conhece essa baixa"

    connect.reverse_refuse = None
    again = undo(client, ref, paid["auth"], reason="wrong_match")
    assert again.json()["status"] == "aplicada"
    assert [r[1] for r in connect.reversals] == ["fin-rev-000001", "fin-rev-000002"]


def test_a_second_request_while_one_waits_is_409(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    ref = paid["refs"][0]
    connect.reverse_down = True

    waiting = undo(client, ref, paid["auth"], reason="wrong_match")
    second = undo(client, ref, paid["auth"], reason="wrong_match")

    assert waiting.json()["status"] == "pendente_envio"
    assert (second.status_code, second.json()["detail"]) == (
        409,
        "Já existe um pedido para desfazer essa baixa",
    )
    # esperando o Connect, nada muda aqui
    assert db_session.query(PaymentRequest).filter_by(paymentRef=ref).one().status == "aplicada"
    assert [p[0] for p in _payments(db_session, paid["payable"])] == ["pagamento", "pagamento"]


def test_the_dispatcher_sends_the_request_that_waited_for_the_connect(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    from core.dispatcher import run_once

    connect.reverse_down = True
    undo(client, paid["refs"][0], paid["auth"], reason="wrong_match")
    reversal = db_session.query(PaymentReversal).one()
    assert (reversal.status, reversal.lastError) == ("pendente_envio", "unavailable")

    connect.reverse_down = False
    own_session = sessionmaker(bind=db_session.get_bind())  # a rodada fecha a sessão que usa
    run_once(connect, own_session)
    run_once(connect, own_session)  # nada a reenviar, nada desfeito duas vezes

    db_session.refresh(reversal)
    assert reversal.status == "aplicada"
    assert len(connect.reversals) == 1
    assert [p[0] for p in _payments(db_session, paid["payable"])].count("estorno") == 1


def test_a_lost_response_is_checked_and_not_sent_again(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    connect.reverse_lose_response = True

    response = undo(client, paid["refs"][0], paid["auth"], reason="wrong_match")

    assert response.json()["status"] == "aplicada"
    assert len(connect.reversals) == 1  # o GET mostrou que o Connect desfez


def test_a_lost_request_is_sent_again_with_the_same_key(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    connect.reverse_lose_request = True

    response = undo(client, paid["refs"][0], paid["auth"], reason="wrong_match")

    assert response.json()["status"] == "aplicada"
    assert [r[1] for r in connect.reversals] == ["fin-rev-000001", "fin-rev-000001"]


def test_not_reversible_for_our_own_request_already_applied_is_applied_here(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    ref = paid["refs"][0]
    # o Connect desfez com a nossa chave, a resposta se perdeu e a chave venceu (24 h)
    connect.applied[ref] = replace(
        connect.applied[ref], status="reversed", reversed_at=datetime.now(UTC)
    )

    response = undo(client, ref, paid["auth"], reason="wrong_match")

    assert response.json()["status"] == "aplicada"
    assert db_session.query(PaymentRequest).filter_by(paymentRef=ref).one().status == "desfeita"


def test_the_reversed_warning_applies_a_waiting_request_without_another_post(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    ref = paid["refs"][0]
    connect.reverse_down = True
    undo(client, ref, paid["auth"], reason="wrong_match")
    connect.reverse_down = False
    connect.applied[ref] = replace(
        connect.applied[ref], status="reversed", reversed_at=datetime.now(UTC)
    )

    assert reversals.resolve(db_session, connect, {ref}) == 1
    assert reversals.resolve(db_session, connect, {ref}) == 0

    assert connect.reversals == []
    assert db_session.query(PaymentReversal).one().status == "aplicada"


def test_two_timeouts_keep_the_request_sent_and_the_next_round_sends_it_again(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    connect.reverse_timeouts = 2  # o POST e o reenvio não chegam

    response = undo(client, paid["refs"][0], paid["auth"], reason="wrong_match")

    assert response.json() == {
        "status": "enviada",
        "message": "Pedido enviado: esperando o P+ Connect confirmar",
    }
    reversal = db_session.query(PaymentReversal).one()
    assert (reversal.status, reversal.lastError) == ("enviada", "timeout")
    # a rodada logo depois não reenvia: a rota ainda podia estar no meio do envio
    assert reversals.dispatch(db_session, connect) == 0
    reversal.sentAt = datetime.now(UTC) - reversals.RESEND_AFTER - timedelta(seconds=1)
    db_session.commit()

    assert reversals.dispatch(db_session, connect) == 1
    assert {r[1] for r in connect.reversals} == {"fin-rev-000001"}


def test_the_same_request_still_in_progress_in_the_connect_is_not_a_refusal(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    ref = paid["refs"][0]
    connect.reverse_in_progress = True  # 409 idempotency_conflict: o mesmo pedido em andamento

    response = undo(client, ref, paid["auth"], reason="wrong_match")

    assert response.json()["status"] == "enviada"
    reversal = db_session.query(PaymentReversal).one()
    assert (reversal.status, reversal.lastError) == ("enviada", reversals.IN_PROGRESS)
    assert db_session.query(Notification).filter_by(type="reversal_refused").count() == 0
    # o primeiro termina lá, e o aviso do Connect aplica aqui
    connect.reverse_in_progress = False
    connect.applied[ref] = replace(
        connect.applied[ref], status="reversed", reversed_at=datetime.now(UTC)
    )
    assert reversals.resolve(db_session, connect, {ref}) == 1
    assert db_session.query(PaymentRequest).filter_by(paymentRef=ref).one().status == "desfeita"


def test_a_refusal_that_the_connect_reverses_later_is_applied_by_the_warning(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    ref = paid["refs"][0]
    connect.reverse_refuse = "not_reversible"

    refused = undo(client, ref, paid["auth"], reason="wrong_match")
    assert refused.json() == {
        "status": "recusada",
        "message": "O Connect diz que essa baixa não pode ser desfeita",
    }
    # o Connect desfez depois (o pedido estava em andamento): ele é quem diz
    connect.applied[ref] = replace(
        connect.applied[ref], status="reversed", reversed_at=datetime.now(UTC)
    )
    assert reversals.resolve(db_session, connect, {ref}) == 1
    assert db_session.query(PaymentReversal).one().status == "aplicada"
    assert [p[0] for p in _payments(db_session, paid["payable"])].count("estorno") == 1


def test_the_reversed_event_from_the_webhook_applies_the_waiting_request(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    paid: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(webhook, "CONNECT_WEBHOOK_SECRET", SECRET)
    ref = paid["refs"][0]
    connect.reverse_down = True
    undo(client, ref, paid["auth"], reason="wrong_match")
    connect.reverse_down = False
    connect.applied[ref] = replace(
        connect.applied[ref], status="reversed", reversed_at=datetime.now(UTC)
    )

    assert post(client, event(41, "payment.reversed", paymentRef=ref)).status_code == 204
    run(db_session, connect, payroll=False)

    db_session.expire_all()
    assert db_session.query(PaymentReversal).one().status == "aplicada"
    assert connect.reversals == []  # o aviso só consulta; quem envia é o despachante


def test_a_super_admin_also_undoes(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    paid: dict[str, Any],
) -> None:
    boss = make_user(email="super@pesquisemais.com.br", role="superadmin")

    response = undo(client, paid["refs"][0], _headers(boss), reason="wrong_match")

    assert response.json()["status"] == "aplicada"
    assert connect.reversals[0][5] == boss.id


def test_the_day_the_money_came_back_in_a_closed_month_is_refused(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    admin: User,
    paid: dict[str, Any],
) -> None:
    payable: Payable = paid["payable"]
    db_session.add(
        PeriodClosing(company_id=payable.company_id, month="2026-03", closed_by_id=admin.id)
    )
    db_session.commit()

    response = undo(
        client, paid["refs"][0], paid["auth"], reason="bank_reversal", reversedOn="2026-03-05"
    )

    assert response.status_code == 409 and "março/2026" in response.json()["detail"]
    assert connect.reversals == []


def test_the_dispatcher_survives_a_broken_connect_setup(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise ValueError("CONNECT_BASE_URL inválida")

    monkeypatch.setattr(dispatcher, "get_connect", broken)
    own_session = sessionmaker(bind=db_session.get_bind())

    assert dispatcher.run_once(None, own_session) == 0


def test_a_closed_month_refuses_before_and_after_the_connect_it_only_warns(
    client: TestClient,
    db_session: Session,
    connect: FakeConnect,
    admin: User,
    paid: dict[str, Any],
) -> None:
    payable: Payable = paid["payable"]
    ref = paid["refs"][0]
    closing = PeriodClosing(company_id=payable.company_id, month="2026-02", closed_by_id=admin.id)
    db_session.add(closing)
    db_session.commit()

    before = undo(client, ref, paid["auth"], reason="wrong_match")
    assert before.status_code == 409 and "fevereiro/2026" in before.json()["detail"]
    assert connect.reversals == []

    # pedido gravado com o mês aberto; o mês fecha antes de o Connect responder
    db_session.delete(closing)
    db_session.commit()
    connect.reverse_down = True
    undo(client, ref, paid["auth"], reason="wrong_match")
    db_session.add(
        PeriodClosing(company_id=payable.company_id, month="2026-02", closed_by_id=admin.id)
    )
    db_session.commit()
    connect.reverse_down = False
    reversals.dispatch(db_session, connect)

    reversal = db_session.query(PaymentReversal).one()
    assert (reversal.status, reversal.lastError) == ("aplicada", "periodo_fechado")
    assert db_session.query(PaymentRequest).filter_by(paymentRef=ref).one().status == "desfeita"
    # o Connect desfez; a baixa da conta espera a reabertura, com aviso
    assert [p[0] for p in _payments(db_session, payable)] == ["pagamento", "pagamento"]
    assert db_session.query(Notification).filter_by(type="reversal_period_closed").count() >= 1
    # a aba mostra o que houve, e o estorno daqui não é o caminho
    shown = client.get(f"/payables/{payable.id}", headers=paid["auth"]).json()
    e1 = next(p for p in shown["payments"] if p["transactionId"] == "E1")
    assert (e1["connectStatus"], e1["reversalMessage"]) == ("desfeita", reversals.CLOSED_LATER_TEXT)
    by_hand = client.post(
        f"/payables/{payable.id}/payments/{e1['id']}/reverse",
        json={"kind": "estorno", "reason": "Errado"},
        headers=paid["auth"],
    )
    assert (by_hand.status_code, by_hand.json()["detail"]) == (409, reversals.CLOSED_LATER_TEXT)
    # a rodada não repete o aviso enquanto o mês segue fechado
    warned = db_session.query(Notification).filter_by(type="reversal_period_closed").count()
    reversals.dispatch(db_session, connect)
    assert db_session.query(Notification).filter_by(type="reversal_period_closed").count() == warned

    # reabrir o mês lança o estorno sozinho
    period_closing.reopen(db_session, payable.company_id, "2026-02", "Desfazer a baixa", admin)

    db_session.expire_all()
    assert [p[0] for p in _payments(db_session, payable)] == ["pagamento", "pagamento", "estorno"]
    assert db_session.query(PaymentReversal).one().lastError is None
    assert reversals.payment_states(db_session, payable)[e1["id"]]["reversalMessage"] is None


def test_the_manual_reversal_of_a_connect_payment_is_refused(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    payable: Payable = paid["payable"]
    payment = db_session.query(PayablePayment).filter_by(payable_id=payable.id).first()
    assert payment is not None

    one = client.post(
        f"/payables/{payable.id}/payments/{payment.id}/reverse",
        json={"kind": "estorno", "reason": "Errado"},
        headers=paid["auth"],
    )
    many = client.post(
        f"/payables/{payable.id}/payments/reverse",
        json={"paymentIds": [payment.id], "reason": "Errado"},
        headers=paid["auth"],
    )

    expected = "Essa baixa foi dada no P+ Connect: use Desfazer baixa, que desfaz lá e aqui"
    assert (one.status_code, one.json()["detail"]) == (409, expected)
    assert (many.status_code, many.json()["detail"]) == (409, expected)
    assert [p[0] for p in _payments(db_session, payable)] == ["pagamento", "pagamento"]


def test_a_payment_the_connect_refused_is_reversed_here_as_before(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    """O Connect nunca aplicou essa baixa (recusou): o estorno e o Pix devolvido daqui valem."""
    payable: Payable = paid["payable"]
    request = db_session.query(PaymentRequest).filter_by(paymentRef=paid["refs"][1]).one()
    request.status = "recusada"
    request.lastError = "already_paid"
    db_session.commit()
    second = next(p for p in _payments_rows(db_session, payable) if p.transactionId == "E2")

    returned = client.post(
        f"/payables/{payable.id}/payments/{second.id}/reverse",
        json={"kind": "devolucao", "reason": "A pessoa devolveu", "on": "2026-02-20"},
        headers=paid["auth"],
    )

    assert returned.status_code == 200, returned.text
    assert [p[0] for p in _payments(db_session, payable)] == ["pagamento", "pagamento", "devolucao"]
    assert connect.reversals == []


def test_a_payment_of_a_regular_payable_has_no_connect_state(
    client: TestClient, db_session: Session, connect: FakeConnect, paid: dict[str, Any]
) -> None:
    assert len(reversals.payment_states(db_session, paid["payable"])) == 2
    paid["payable"].origin = "manual"
    db_session.commit()
    assert reversals.payment_states(db_session, paid["payable"]) == {}
