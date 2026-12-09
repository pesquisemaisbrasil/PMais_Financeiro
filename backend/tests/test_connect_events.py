# ruff: noqa: F811  (as fixtures importadas são reusadas pelo nome)
"""Eventos do P+ Connect (fase 2 da integração): o webhook assinado, a rodada que relê o Connect e
o feed `GET /events`. O Connect é sempre simulado."""

import asyncio
import hashlib
import hmac
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api import connect_events as webhook
from core import dispatcher
from models.connect_event import ConnectFeedCursor, InboundEvent
from models.connect_payable_item import ConnectPayableItem
from models.payable import PayableItem
from models.project_ref import ProjectRef
from models.receipt import PaymentReceipt, PaymentRequest, ReceiptBatch
from schemas.connect_contract import EventEnvelope
from services import connect_events, connect_payroll
from services.connect_gateway import ConnectProject, PaymentApplied
from tests.fakes import FakeConnect
from tests.test_connect_payroll import FIRST, NOW, START, advance, connect, item, payables, world  # noqa: F401

SECRET = "segredo-do-webhook-so-de-teste"
URL = "/integrations/v1/connect-events"
EVENTS = Path(__file__).parent / "contract" / "v1" / "events"
# os eventos chegam à conta Do Connect de lançamentos já aprovados na Conferência do Connect
# (a aprovação em si: test_conferencia_do_connect.py)
pytestmark = pytest.mark.usefixtures("everything_approved")


@pytest.fixture(autouse=True)
def secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhook, "CONNECT_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(dispatcher, "CONNECT_PAYROLL_FROM", START)


def event(seq: int, kind: str, **data: Any) -> dict[str, Any]:
    return {
        "eventId": f"00000000-0000-4000-8000-{seq:012d}",
        "seq": seq,
        "type": kind,
        "version": 1,
        "occurredAt": "2026-12-03T14:00:00Z",
        "data": data,
    }


def launched(seq: int, project: int = 12) -> dict[str, Any]:
    return event(seq, "interviews.launched", projectId=project, interviewerId=87, interviewIds=[1])


def headers(body: bytes, ts: int | None = None, secret: str = SECRET) -> dict[str, str]:
    stamp = str(int(time.time()) if ts is None else ts)
    digest = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Event-Id": "ignorado-o-do-corpo-vale",
        "X-Timestamp": stamp,
        "X-Signature": f"sha256={digest}",
    }


def post(client: TestClient, payload: dict[str, Any] | bytes, **kw: Any) -> Any:
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return client.post(URL, content=body, headers=headers(body, **kw))


def stored(db: Session) -> list[tuple[str, str, str | None]]:
    db.expire_all()
    return [
        (e.type, e.source, e.outcome)
        for e in db.query(InboundEvent).order_by(InboundEvent.seq, InboundEvent.id)
    ]


def run(db: Session, connect: FakeConnect, **kw: Any) -> int | None:
    kw.setdefault("payroll", True)
    return dispatcher.events_once(connect, lambda: db, **kw)


# ---- webhook ----


def test_a_signed_event_is_stored_once_and_answered_with_204(
    client: TestClient, db_session: Session
) -> None:
    first = post(client, launched(10453))
    assert (first.status_code, first.content) == (204, b"")
    # o mesmo aviso de novo (reenvio do Connect): 204 e nada novo guardado
    assert post(client, launched(10453)).status_code == 204
    assert stored(db_session) == [("interviews.launched", "webhook", None)]
    row = db_session.query(InboundEvent).one()
    # só o que reler: o projeto, sem a pessoa nem as entrevistas
    assert (row.eventId, row.seq, row.connect_project_id, row.processedAt) == (
        "00000000-0000-4000-8000-000000010453",
        10453,
        12,
        None,
    )


def test_a_wrong_signature_or_an_old_event_is_refused(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = json.dumps(launched(1)).encode()
    forged = client.post(URL, content=body, headers=headers(body, secret="outro-segredo"))
    assert (forged.status_code, forged.json()["detail"]) == (401, "Assinatura inválida")
    # o corpo mexido depois de assinado também não passa
    changed = client.post(URL, content=body + b" ", headers=headers(body))
    assert changed.status_code == 401
    unsigned = client.post(URL, content=body, headers={"Content-Type": "application/json"})
    assert (unsigned.status_code, unsigned.json()["detail"]) == (401, "Assinatura inválida")
    # caractere fora do ASCII na assinatura: 401, não 500
    odd: dict[str, Any] = {**headers(body), "X-Signature": "sha256=é".encode()}
    accented = client.post(URL, content=body, headers=odd)
    assert (accented.status_code, accented.json()["detail"]) == (401, "Assinatura inválida")
    old = post(client, launched(1), ts=int(time.time()) - 600)
    assert (old.status_code, old.json()["detail"]) == (401, "Evento fora da janela de tempo")
    future = post(client, launched(1), ts=int(time.time()) + 600)
    assert future.status_code == 401
    # sem segredo configurado, nenhum aviso entra
    monkeypatch.setattr(webhook, "CONNECT_WEBHOOK_SECRET", "")
    assert post(client, launched(1), secret="").status_code == 401
    assert stored(db_session) == []


@pytest.mark.parametrize(
    "payload",
    [
        b"isto nao e json",
        {"eventId": "x", "seq": 1},  # sem tipo, versão nem data
        event(5, "interviews.launched", interviewerId=87, interviewIds=[1]),  # sem projeto
        event(6, "payment.applied", interviewIds=[1]),  # sem paymentRef
    ],
)
def test_a_signed_body_outside_the_contract_gets_422(
    client: TestClient, db_session: Session, payload: dict[str, Any] | bytes
) -> None:
    answer = post(client, payload)
    assert (answer.status_code, answer.json()["detail"]) == (
        422,
        "O evento não segue o contrato do P+ Connect",
    )
    assert stored(db_session) == []


def test_every_contract_example_is_accepted_and_only_unknown_types_are_ignored(
    client: TestClient, db_session: Session
) -> None:
    for n, path in enumerate(sorted(EVENTS.glob("*.json"))):
        payload = json.loads(path.read_text(encoding="utf-8"))
        # dois exemplos do Connect repetem o mesmo eventId (o repetido não entra de novo)
        payload["eventId"] = f"00000000-0000-4000-9000-{n:012d}"
        assert post(client, payload).status_code == 204, path.name
    # tipo novo do v1 (aditivo): aceito e ignorado
    assert post(client, event(20000, "interviewer.something_new", interviewerId=87)).status_code
    outcomes = {kind: outcome for kind, _, outcome in stored(db_session)}
    # versão diferente de 1, mesmo de tipo conhecido e com outro formato: 204, ignorado
    v2 = {**event(20001, "advances.changed", algoNovo=True), "version": 2}
    assert post(client, v2).status_code == 204
    assert stored(db_session)[-1] == ("advances.changed", "webhook", "ignorado")
    assert outcomes == {
        "advances.changed": None,
        "interviews.changed": None,
        "interviews.launched": None,
        "payment.applied": None,
        "payment.reversed": None,
        "project.budget.changed": None,
        "project.changed": None,
        # fase 3 (04/12): a nota do projeto é relida e a chave trocada marca a conta
        "interviewer.fiscal_changed": None,
        "interviewer.pix_changed": None,
        "interviewer.something_new": "ignorado",
    }


def test_a_body_too_large_is_refused_before_being_read(client: TestClient) -> None:
    body = json.dumps(event(1, "interviews.launched", projectId=12, interviewIds=[1] * 40000))
    answer = client.post(URL, content=body.encode(), headers=headers(body.encode()))
    assert (answer.status_code, answer.json()["detail"]) == (413, "Pedido grande demais")


# ---- a rodada que relê o Connect ----


def test_a_launch_reaches_the_mirror_and_the_payable_through_the_webhook(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    connect.advances = [advance(31, 87, "100.00")]
    assert post(client, launched(1)).status_code == 204
    changed = {"projectId": 12, "interviewerId": 87, "advanceIds": [31], "change": "launched"}
    assert post(client, event(2, "advances.changed", **changed)).status_code == 204
    assert run(db_session, connect) == 2
    assert stored(db_session) == [
        ("interviews.launched", "webhook", "feito"),
        ("advances.changed", "webhook", "feito"),
    ]
    mirror = {(i.kind, str(i.amount)) for i in db_session.query(ConnectPayableItem)}
    assert mirror == {("entrevista", "40.00"), ("adiantamento", "100.00")}
    assert payables(db_session)[FIRST].amount == 140
    # os dois avisos do mesmo projeto: uma leitura só
    assert connect.payables_since == [(12, None)]
    assert connect.advances_read == [12]
    # nada mais a fazer: a rodada seguinte não chama o Connect
    assert run(db_session, connect) == 0
    assert connect.advances_read == [12]


def test_the_connect_down_leaves_the_events_waiting_and_nothing_changes(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    post(client, launched(1))
    connect.down = True
    assert run(db_session, connect) is None
    assert stored(db_session) == [("interviews.launched", "webhook", None)]
    assert db_session.query(ConnectPayableItem).count() == 0
    assert payables(db_session) == {}
    connect.down = False
    assert run(db_session, connect) == 1
    assert db_session.query(ConnectPayableItem).count() == 1


def test_with_the_payroll_off_the_payable_events_are_ignored(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    post(client, launched(1))
    assert run(db_session, connect, payroll=False) == 1
    assert stored(db_session) == [("interviews.launched", "webhook", "ignorado")]
    assert connect.payables_since == []


def test_a_project_change_rereads_the_projects(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.projects = [ConnectProject(12, "Pesquisa nova", 30, updated_at=NOW)]
    post(client, event(1, "project.changed", projectId=12, fields=["title"]))
    assert run(db_session, connect, payroll=False) == 1
    assert connect.projects_since == [None]  # o espelho ainda não tinha data: lê todos
    assert db_session.query(ProjectRef).one().title == "Pesquisa nova"
    assert stored(db_session) == [("project.changed", "webhook", "feito")]


def baixa(db: Session, world: dict[str, Any], status: str) -> PaymentRequest:
    """O pedido de baixa feito aqui que o exemplo `payment.applied.json` do contrato aponta."""
    batch = ReceiptBatch(project_ref_id=world["ref"].id, status="confirmado", partsExpected=1)
    db.add(batch)
    db.flush()
    receipt = PaymentReceipt(batch_id=batch.id, page=1, group="no_projeto", status="pago")
    db.add(receipt)
    db.flush()
    request = PaymentRequest(receipt_id=receipt.id, paymentRef="fin-pay-000231", status=status)
    db.add(request)
    db.commit()
    return request


def test_a_payment_event_rereads_the_project_of_a_baixa_made_here(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    baixa(db_session, world, "aplicada")
    post(client, json.loads((EVENTS / "payment.applied.json").read_text()))
    post(client, event(2, "payment.reversed", paymentRef="fin-pay-999999"))  # não saiu daqui
    assert run(db_session, connect) == 2
    assert connect.payables_since == [(12, None)]
    assert sorted(stored(db_session)) == [
        ("payment.applied", "webhook", "feito"),
        ("payment.reversed", "webhook", "ignorado"),
    ]


def test_a_payment_event_confirms_a_waiting_request_without_sending_it_again(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    """A resposta do POST não voltou (`enviada`) e o Connect avisa que aplicou: o aviso confirma o
    pedido só com `GET /payments/{ref}`, sem outro POST junto com o do despachante (C3, 04/12)."""
    request_id = baixa(db_session, world, "enviada").id
    connect.applied["fin-pay-000231"] = PaymentApplied("fin-pay-000231", [1], NOW)
    post(client, json.loads((EVENTS / "payment.applied.json").read_text()))
    assert run(db_session, connect) == 1
    db_session.expire_all()
    assert db_session.get(PaymentRequest, request_id).status == "aplicada"  # type: ignore[union-attr]
    assert connect.orders == []  # nenhum POST /payments


def test_with_the_writes_locked_a_payment_event_calls_nothing(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    request_id = baixa(db_session, world, "enviada").id
    connect.writes_enabled = False
    connect.payment_down = True  # se o aviso chamasse o Connect, a rodada falharia
    post(client, json.loads((EVENTS / "payment.applied.json").read_text()))
    assert run(db_session, connect) == 1
    db_session.expire_all()
    assert db_session.get(PaymentRequest, request_id).status == "enviada"  # type: ignore[union-attr]


def test_a_fiscal_change_rereads_the_invoice_of_the_project_right_away(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    """Fase 3 (04/12): a nota enviada no Connect tira o "NF pendente" da conta Do Connect na hora,
    sem esperar a leitura completa do dia. Sem projeto (NF ou RPA escolhido), fica para ela."""
    connect.payables = [item(1, 91, "150.00")]
    connect_payroll.sync_payroll(db_session, connect, launched_from=START, incremental=False)
    line = db_session.query(PayableItem).filter_by(connect_interviewer_id=91).one()
    assert (line.documentType, line.invoiceStatus) == ("NF", "Pendente")
    connect.fiscal[91] = ("NF", "received")
    post(client, event(2, "interviewer.fiscal_changed", interviewerId=91, projectId=12))
    # sem projeto: já chega como ignorado, sem esperar a rodada
    post(client, event(3, "interviewer.fiscal_changed", interviewerId=91))
    assert run(db_session, connect) == 1
    db_session.expire_all()
    line = db_session.query(PayableItem).filter_by(connect_interviewer_id=91).one()
    assert (line.documentType, line.invoiceStatus) == ("NF", "Recebida")
    assert sorted(stored(db_session)) == [
        ("interviewer.fiscal_changed", "webhook", "feito"),
        ("interviewer.fiscal_changed", "webhook", "ignorado"),
    ]


def test_with_the_feed_on_the_periodic_round_leaves_the_advances_to_the_event(
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    connect.advances = [advance(31, 87, "100.00")]
    monkeypatch.setattr(dispatcher, "_last_full_read", None)
    monkeypatch.setattr(dispatcher, "CONNECT_FEED_SECONDS", 300)
    # a leitura completa (na subida e uma vez por dia) relê os adiantamentos de todo projeto
    assert dispatcher.sync_projects_once(connect, lambda: db_session, now=NOW, payroll=True)
    assert connect.advances_read == [12, 12]  # a folha e a conferência diária
    # a rodada periódica, não: o adiantamento chega pelo `advances.changed`
    connect.advances = []
    later = NOW + timedelta(minutes=1)
    assert dispatcher.sync_projects_once(connect, lambda: db_session, now=later, payroll=True)
    assert connect.advances_read == [12, 12]
    # e a lista que não foi lida não apaga o adiantamento do espelho
    db_session.expire_all()
    advance_row = db_session.query(ConnectPayableItem).filter_by(kind="adiantamento").one()
    assert advance_row.status == "a_pagar"
    assert payables(db_session)[FIRST].amount == 140


def test_without_the_feed_the_periodic_round_still_reads_the_advances(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    connect_payroll.sync_payroll(db_session, connect, launched_from=START, incremental=False)
    connect_payroll.sync_payroll(db_session, connect, launched_from=START)
    assert connect.advances_read == [12, 12]


# ---- o feed ----


def envelope(payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope.model_validate(payload)


def cursor(db: Session) -> int | None:
    db.expire_all()
    row = db.get(ConnectFeedCursor, 1)
    return None if row is None else int(row.seq)


def test_the_feed_brings_what_the_webhook_missed_and_advances_the_cursor(
    client: TestClient, db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    post(client, launched(1))  # este chegou pelo webhook
    connect.events = [envelope(launched(1)), envelope(launched(2)), envelope(launched(4))]
    # os três esperavam: o do webhook e os dois que só o feed trouxe
    assert run(db_session, connect, feed=True) == 3
    assert stored(db_session) == [
        ("interviews.launched", "webhook", "feito"),
        ("interviews.launched", "feed", "feito"),
        ("interviews.launched", "feed", "feito"),
    ]
    assert cursor(db_session) == 4
    # segue até a página vir vazia; na próxima, continua de onde parou
    assert connect.events_after == [0, 4]
    assert db_session.query(ConnectPayableItem).count() == 1
    connect.events.append(envelope(launched(7)))
    assert run(db_session, connect, feed=True) == 1
    assert (cursor(db_session), connect.events_after[2:]) == (7, [4, 7])


def test_the_feed_reads_page_after_page(
    db_session: Session, connect: FakeConnect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connect_events, "FEED_PAGE", 2)
    changed = {"interviewerId": 87, "changedAt": "2026-12-03T14:00:00Z"}
    connect.events = [envelope(event(n, "interviewer.pix_changed", **changed)) for n in range(1, 6)]
    assert connect_events.read_feed(db_session, connect).stored == 5
    assert connect.events_after == [0, 2, 4, 5]
    assert cursor(db_session) == 5


def test_events_purged_before_being_read_trigger_a_full_read(
    db_session: Session, connect: FakeConnect, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(dispatcher, "_last_full_read", NOW)
    # o Connect só guarda 30 dias: o menor que sobrou é o 9120, e o feed nunca leu nada
    connect.events = [envelope(launched(9120)), envelope(launched(9121))]
    connect.oldest_seq = 9120
    assert run(db_session, connect, feed=True, payroll=False) == 2
    assert dispatcher._last_full_read is None
    assert "leitura completa" in caplog.text
    assert connect.events_after == [0, 9121]
    # do 9121 em diante nada sumiu: sem nova leitura completa
    monkeypatch.setattr(dispatcher, "_last_full_read", NOW)
    run(db_session, connect, feed=True, payroll=False)
    assert dispatcher._last_full_read == NOW


def test_after_a_full_read_the_cursor_jumps_to_what_the_connect_still_keeps(
    db_session: Session, connect: FakeConnect
) -> None:
    # nada visível ainda (o feed só mostra avisos com 5 s), mas o menor guardado é o 9120
    connect.oldest_seq = 9120
    assert connect_events.read_feed(db_session, connect).full_check
    assert cursor(db_session) == 9119
    # a próxima leitura não pede outra leitura completa
    assert not connect_events.read_feed(db_session, connect).full_check
    assert connect.events_after == [0, 9119]


def test_the_connect_down_keeps_the_feed_cursor(db_session: Session, connect: FakeConnect) -> None:
    connect.events = [envelope(launched(1))]
    connect_events.read_feed(db_session, connect)
    connect.events.append(envelope(launched(2)))
    connect.down = True
    assert run(db_session, connect, feed=True) is None
    assert cursor(db_session) == 1
    assert [kind for kind, _, _ in stored(db_session)] == ["interviews.launched"]


def test_events_handled_more_than_35_days_ago_are_purged(
    db_session: Session, connect: FakeConnect
) -> None:
    old = datetime.now(UTC) - timedelta(days=36)
    connect_events.store(db_session, [envelope(launched(1)), envelope(launched(2))], "webhook")
    connect_events.store(db_session, [envelope(launched(3))], "webhook")
    first, second, third = db_session.query(InboundEvent).order_by(InboundEvent.seq).all()
    first.processedAt = old
    second.processedAt = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    connect_events.read_feed(db_session, connect)
    db_session.expire_all()
    # o novo e o que ainda espera ficam
    assert [e.seq for e in db_session.query(InboundEvent).order_by(InboundEvent.seq)] == [2, 3]


def test_with_the_feed_off_the_events_round_also_purges(
    db_session: Session, connect: FakeConnect
) -> None:
    """Só o webhook ligado (`CONNECT_FEED_SECONDS=0`): a rodada dos avisos também expurga (S7)."""
    connect_events.store(db_session, [envelope(launched(1))], "webhook")
    db_session.query(InboundEvent).one().processedAt = datetime.now(UTC) - timedelta(days=36)
    db_session.commit()
    connect_events.store(db_session, [envelope(launched(2))], "webhook")
    db_session.commit()
    assert run(db_session, connect, feed=False) == 1
    assert [(e.seq, e.outcome) for e in db_session.query(InboundEvent)] == [(2, "feito")]


def test_a_repeated_event_with_a_long_id_is_stored_once(db_session: Session) -> None:
    """O `eventId` é guardado com 64 caracteres: o repetido é comparado assim (C4)."""
    long_id = {**launched(1), "eventId": "x" * 80}
    assert connect_events.store(db_session, [envelope(long_id)], "feed") == 1
    db_session.commit()
    assert connect_events.store(db_session, [envelope(long_id)], "webhook") == 0
    db_session.commit()
    assert db_session.query(InboundEvent).count() == 1


class Stop(Exception):
    pass


def test_the_events_loop_reads_the_feed_on_start_and_then_every_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[bool] = []
    clock = iter([0.0, 2.0, 301.0, 302.0])

    def fake_once(**kw: Any) -> int:
        calls.append(kw["feed"])
        if len(calls) == 4:
            raise Stop
        return 0

    monkeypatch.setattr(dispatcher, "events_once", fake_once)
    monkeypatch.setattr(dispatcher, "monotonic", lambda: next(clock))
    with pytest.raises(Stop):
        asyncio.run(dispatcher.events_loop(300, tick=0))
    assert calls == [True, False, True, False]
