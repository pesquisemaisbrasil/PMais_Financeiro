"""Registro das chamadas da integração com o P+ Connect (fase 5, `integration_call_logs`): cada
tentativa do Financeiro ao Connect e cada aviso do webhook viram uma linha, sem corpo, parâmetros
nem ids na rota, e o registro nunca derruba a integração. O Connect é sempre simulado."""

import contextlib
import json
import queue
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api import connect_events as webhook
from models.connect_event import InboundEvent
from models.integration_call_log import IntegrationCallLog
from scripts import connect_calls
from services import connect_events, connect_gateway, integration_calls
from services.connect_gateway import ConnectTimeout, ConnectUnavailable
from services.connect_http import HttpConnect
from services.integration_calls import IN, OUT, QUEUE_MAX, Call, route_template
from tests.test_connect_events import SECRET as WEBHOOK_SECRET
from tests.test_connect_events import URL, headers, launched
from tests.test_connect_http import BASE, SECRET, FakeResponse, FakeSession, token

START_WRITER = integration_calls._start_writer


@pytest.fixture(autouse=True)
def fresh_purge(monkeypatch: pytest.MonkeyPatch) -> None:
    # a limpeza roda no máximo uma vez por hora: cada teste começa sem a última
    monkeypatch.setattr(integration_calls, "_last_purge", None)
    monkeypatch.setattr(webhook, "CONNECT_WEBHOOK_SECRET", WEBHOOK_SECRET)
    # fila nova e sem a thread: o teste grava com `drain`, na sessão do teste
    monkeypatch.setattr(integration_calls, "_queue", queue.Queue(maxsize=QUEUE_MAX))
    monkeypatch.setattr(integration_calls, "_start_writer", lambda: None)


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waited: list[float] = []
    monkeypatch.setattr("services.connect_http.time.sleep", waited.append)
    return waited


@pytest.fixture
def noted() -> list[Call]:
    return []


@pytest.fixture
def session() -> FakeSession:
    fake = FakeSession()
    fake.add("POST /oauth/token", token())
    return fake


@pytest.fixture
def connect(session: FakeSession, noted: list[Call]) -> HttpConnect:
    return HttpConnect(
        BASE, "financeiro-teste", SECRET, session=session, writes_enabled=True, on_call=noted.append
    )


def shape(call: Call) -> tuple[object, ...]:
    """A linha sem a duração, que muda a cada rodada."""
    return (
        call.direction,
        call.method,
        call.route,
        call.status,
        call.failure,
        call.request_id,
        call.attempt,
    )


def test_the_route_keeps_no_ids_nor_query() -> None:
    assert route_template("/integrations/v1/projects/12/budget") == (
        "/integrations/v1/projects/{id}/budget"
    )
    assert route_template("/integrations/v1/payments/fin-pay-000123/reversal") == (
        "/integrations/v1/payments/{id}/reversal"
    )
    # texto inesperado no caminho (um nome, uma chave) também vira {id}
    assert route_template("/integrations/v1/interviewers/ana@exemplo.invalid") == (
        "/integrations/v1/interviewers/{id}"
    )
    assert route_template("/integrations/v1/events?after=10&limit=500") == "/integrations/v1/events"
    assert route_template("/oauth/token") == "/oauth/token"
    assert len(route_template("/" + "x/" * 200)) == 120


def test_every_attempt_to_the_connect_is_noted_without_body_or_params(
    connect: HttpConnect, session: FakeSession, noted: list[Call], sleeps: list[float]
) -> None:
    session.add(
        "GET /integrations/v1/projects/12/budget",
        FakeResponse(503),
        FakeResponse(200, {"projectId": 12}),
    )
    assert connect._get("/projects/12/budget", {"projectId": 12}) == {"projectId": 12}
    request_id = session.calls[1]["headers"]["X-Request-Id"]
    route = "/integrations/v1/projects/{id}/budget"
    # o token, e as duas tentativas da mesma leitura com o mesmo X-Request-Id
    assert [shape(call) for call in noted] == [
        (OUT, "POST", "/oauth/token", 200, None, None, 1),
        (OUT, "GET", route, 503, None, request_id, 1),
        (OUT, "GET", route, 200, None, request_id, 2),
    ]
    assert all(call.duration_ms >= 0 for call in noted)
    # nada do que foi pedido (projeto, segredo, token) aparece na linha
    for call in noted:
        assert "12" not in call.route
        assert SECRET not in repr(call) and "Bearer" not in repr(call)


def test_a_retry_after_the_token_expired_is_noted_as_the_next_attempt(
    connect: HttpConnect, session: FakeSession, noted: list[Call]
) -> None:
    session.add("POST /integrations/v1/payments", FakeResponse(401), FakeResponse(201, {"ok": 1}))
    connect._post("/payments", {"paymentRef": "fin-pay-000001"}, idempotency_key="fin-pay-000001")
    request_id = session.calls[1]["headers"]["X-Request-Id"]
    assert [shape(call) for call in noted] == [
        (OUT, "POST", "/oauth/token", 200, None, None, 1),
        (OUT, "POST", "/integrations/v1/payments", 401, None, request_id, 1),
        (OUT, "POST", "/oauth/token", 200, None, None, 1),
        (OUT, "POST", "/integrations/v1/payments", 201, None, request_id, 2),
    ]


@pytest.mark.parametrize(
    ("error", "raised", "failure"),
    [
        (requests.ReadTimeout(), ConnectTimeout, "tempo_esgotado"),
        (requests.ConnectTimeout(), ConnectUnavailable, "sem_conexao"),
        # a conexão caiu depois de o pedido sair: pode ter sido aplicado, não é "sem conexão"
        (requests.ConnectionError(), ConnectTimeout, "erro_de_rede"),
    ],
)
def test_a_call_without_answer_is_noted_with_the_kind_of_failure(
    connect: HttpConnect,
    session: FakeSession,
    noted: list[Call],
    error: Exception,
    raised: type[Exception],
    failure: str,
) -> None:
    session.add("POST /integrations/v1/payments", error)
    with pytest.raises(raised):
        connect._post("/payments", {}, idempotency_key="fin-pay-000001")
    assert shape(noted[-1])[2:5] == ("/integrations/v1/payments", None, failure)


def test_the_failure_never_carries_the_error_message() -> None:
    message = "HTTPConnectionPool(host='connect.test'): ana@exemplo.invalid"
    assert integration_calls.failure_of(requests.RequestException(message)) == "erro_de_rede"
    assert integration_calls.failure_of(requests.ReadTimeout(message)) == "tempo_esgotado"


def test_a_note_that_fails_never_breaks_the_call(session: FakeSession) -> None:
    def broken(call: Call) -> None:
        raise RuntimeError("banco fora do ar")

    session.add("GET /integrations/v1/events", FakeResponse(200, {"items": []}))
    connect = HttpConnect(BASE, "financeiro-teste", SECRET, session=session, on_call=broken)
    assert connect._get("/events", {"after": 0}) == {"items": []}


def test_the_api_client_notes_every_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connect_gateway, "_http", None)
    monkeypatch.setattr(connect_gateway, "CONNECT_BASE_URL", BASE)
    monkeypatch.setattr(connect_gateway, "CONNECT_CLIENT_ID", "financeiro-teste")
    monkeypatch.setattr(connect_gateway, "CONNECT_CLIENT_SECRET", SECRET)
    client = connect_gateway.get_connect()
    assert isinstance(client, HttpConnect)
    # pela fila: a chamada não espera o banco nem segura a trava do token
    assert client._on_call is integration_calls.enqueue


def test_a_key_match_slowed_down_by_the_connect_is_noted_per_attempt(
    connect: HttpConnect, session: FakeSession, noted: list[Call], sleeps: list[float]
) -> None:
    found = {"matches": [{"ref": "rcpt-1", "interviewerId": 87, "inProject": True}]}
    session.add(
        "POST /integrations/v1/pix-key-matches",
        FakeResponse(429, headers={"Retry-After": "2"}),
        FakeResponse(200, found),
    )
    assert connect.match_pix_keys(12, {"rcpt-1": "ana@exemplo.invalid"})["rcpt-1"].interviewer_id
    matches = [shape(c) for c in noted if c.route == "/integrations/v1/pix-key-matches"]
    request_id = matches[0][5]
    assert request_id and matches == [
        (OUT, "POST", "/integrations/v1/pix-key-matches", 429, None, request_id, 1),
        (OUT, "POST", "/integrations/v1/pix-key-matches", 200, None, request_id, 2),
    ]
    assert sleeps == [2.0]  # esperou o que o Connect pediu


def test_a_read_that_keeps_failing_is_noted_once_per_attempt(
    connect: HttpConnect, session: FakeSession, noted: list[Call], sleeps: list[float]
) -> None:
    session.add(
        "GET /integrations/v1/events",
        requests.ReadTimeout(),
        requests.ConnectionError(),
        requests.ReadTimeout(),
    )
    with pytest.raises(ConnectUnavailable):
        connect._get("/events", {"after": 0})
    reads = [shape(call) for call in noted if call.route == "/integrations/v1/events"]
    request_id = reads[0][5]
    assert reads == [
        (OUT, "GET", "/integrations/v1/events", None, "tempo_esgotado", request_id, 1),
        (OUT, "GET", "/integrations/v1/events", None, "erro_de_rede", request_id, 2),
        (OUT, "GET", "/integrations/v1/events", None, "tempo_esgotado", request_id, 3),
    ]


# ---- gravação e limpeza ----


def call(route: str = "/integrations/v1/events", request_id: str | None = "req-1") -> Call:
    return Call(OUT, "GET", route, 200, None, 35, request_id, 1)


def rows(db: Session) -> list[IntegrationCallLog]:
    db.expire_all()
    return db.query(IntegrationCallLog).order_by(IntegrationCallLog.id).all()


def test_write_saves_one_row_per_call(db_session: Session) -> None:
    integration_calls.write([call(request_id="x" * 80)], lambda: db_session)
    [row] = rows(db_session)
    assert (row.direction, row.method, row.route, row.status, row.failure) == (
        OUT,
        "GET",
        "/integrations/v1/events",
        200,
        None,
    )
    assert (row.durationMs, row.requestId, row.attempt) == (35, "x" * 64, 1)
    assert row.createdAt is not None


def test_write_never_raises(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_database() -> Session:
        raise RuntimeError("sem banco")

    integration_calls.write([call()], no_database)
    no_table = sessionmaker(bind=create_engine("sqlite://", poolclass=StaticPool))
    # um banco sem a tabela: falham a gravação e, na hora dela, a limpeza
    monkeypatch.setattr(integration_calls, "_last_purge", None)
    integration_calls.write([call()], no_table)
    integration_calls.write([call()], no_table)
    assert caplog.text.count("Não deu para registrar a chamada ao Connect") == 3
    assert caplog.text.count("Não deu para apagar as chamadas antigas") == 1
    assert "req-1" not in caplog.text


def test_a_purge_that_fails_keeps_the_new_rows(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(db: Session) -> int:
        raise RuntimeError("trava")

    monkeypatch.setattr(integration_calls, "purge", broken)
    integration_calls.write([call(), call(request_id="req-2")], lambda: db_session)
    assert [row.requestId for row in rows(db_session)] == ["req-1", "req-2"]
    assert "Não deu para apagar as chamadas antigas" in caplog.text


# ---- a fila e a thread que grava ----


def test_the_api_call_only_queues_and_the_writer_saves_in_one_batch(db_session: Session) -> None:
    earlier = datetime.now(UTC) - timedelta(minutes=30)
    integration_calls.enqueue(call(request_id="a"))
    integration_calls.enqueue(Call(OUT, "POST", "/oauth/token", 200, None, 9, None, 1, earlier))
    assert rows(db_session) == []  # quem chamou não esperou o banco
    assert integration_calls.drain(lambda: db_session) == 2
    first, token_row = rows(db_session)
    assert first.requestId == "a"
    # a hora é a da tentativa, não a da gravação (a fila pode atrasar)
    assert abs((token_row.createdAt.replace(tzinfo=UTC) - earlier).total_seconds()) < 1
    assert integration_calls.drain(lambda: db_session) == 0


def test_a_full_queue_drops_the_note_and_never_blocks(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(integration_calls, "_queue", queue.Queue(maxsize=1))
    integration_calls.enqueue(call())
    integration_calls.enqueue(call(request_id="req-2"))
    assert integration_calls._queue.qsize() == 1
    assert "uma chamada não foi anotada" in caplog.text
    assert "req-2" not in caplog.text


def test_one_writer_thread_runs_in_the_background(monkeypatch: pytest.MonkeyPatch) -> None:
    started = threading.Event()
    finish = threading.Event()

    def loop() -> None:
        started.set()
        finish.wait(5)

    monkeypatch.setattr(integration_calls, "_write_loop", loop)
    monkeypatch.setattr(integration_calls, "_writer", None)
    START_WRITER()
    START_WRITER()
    try:
        assert started.wait(5)
        writer = integration_calls._writer
        assert writer is not None and writer.daemon and writer.is_alive()
        assert [t.name for t in threading.enumerate()].count("registro-chamadas-connect") == 1
    finally:
        finish.set()


def age(now: datetime, row: IntegrationCallLog) -> int:
    return round((now - row.createdAt.replace(tzinfo=UTC)).total_seconds() / 86400)


def test_old_calls_go_away_at_most_once_an_hour_even_without_calls(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)

    def old(days: int, method: str = "GET", status: int | None = 200) -> None:
        db_session.add(
            IntegrationCallLog(
                direction=OUT,
                method=method,
                route="/integrations/v1/events",
                status=status,
                failure=None if status else "tempo_esgotado",
                durationMs=10,
                attempt=1,
                createdAt=now - timedelta(days=days),
            )
        )
        db_session.commit()

    old(91, "POST", 201)  # 90 dias: sai
    old(89, "POST", 201)
    old(8)  # leitura que deu certo: sai em 7 dias
    old(8, status=503)  # leitura com erro: fica os 90 dias
    old(8, status=None)  # sem resposta: fica
    old(6)
    integration_calls.write([call()], lambda: db_session)
    kept = sorted((age(now, row), row.status or 0) for row in rows(db_session))
    assert kept == [(0, 200), (6, 200), (8, 0), (8, 503), (89, 201)]  # 0: sem resposta
    # dentro da mesma hora, a linha velha nova fica para a próxima limpeza
    old(120)
    integration_calls.write([call()], lambda: db_session)
    assert len(rows(db_session)) == 7
    # passada a hora, a limpeza roda mesmo sem chamada nova (a thread acorda sozinha)
    monkeypatch.setattr(integration_calls, "_last_purge", time.monotonic() - 3601)
    assert integration_calls.drain(lambda: db_session) == 0
    assert len(rows(db_session)) == 6  # saiu a de 120 dias


# ---- webhook ----


def test_every_webhook_call_is_noted_without_the_body(
    client: TestClient, db_session: Session
) -> None:
    body = json.dumps(launched(10453)).encode()
    assert client.post(URL, content=body, headers=headers(body)).status_code == 204
    forged = client.post(URL, content=body, headers=headers(body, secret="outro-segredo"))
    assert forged.status_code == 401
    odd = b"isto nao e json"
    assert client.post(URL, content=odd, headers=headers(odd)).status_code == 422
    noted = [
        (row.direction, row.method, row.route, row.status, row.requestId, row.attempt)
        for row in rows(db_session)
    ]
    # o eventId vem do corpo conferido, nunca do cabeçalho; recusado não guarda id nenhum
    assert noted == [
        (IN, "POST", URL, 204, "00000000-0000-4000-8000-000000010453", 1),
        (IN, "POST", URL, 401, None, 1),
        (IN, "POST", URL, 422, None, 1),
    ]


def test_a_webhook_note_that_fails_keeps_the_answer(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_add = integration_calls.add

    def bad_row(db: Session, call: Call) -> None:
        # linha sem direção: o commit da anotação falha depois de o aviso estar guardado
        db.add(IntegrationCallLog(direction=None, method="POST", route=URL, durationMs=0))

    monkeypatch.setattr(integration_calls, "add", bad_row)
    body = json.dumps(launched(10454)).encode()
    assert client.post(URL, content=body, headers=headers(body)).status_code == 204
    # a sessão voltou limpa: o próximo aviso é guardado e anotado
    monkeypatch.setattr(integration_calls, "add", real_add)
    again = json.dumps(launched(10455)).encode()
    assert client.post(URL, content=again, headers=headers(again)).status_code == 204
    db_session.expire_all()
    assert db_session.query(InboundEvent).count() == 2
    assert [row.requestId for row in rows(db_session)] == ["00000000-0000-4000-8000-000000010455"]


def test_a_webhook_that_fails_on_our_side_is_noted_as_500(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_store(db: Session, envelopes: object, source: str) -> None:
        # o banco falha no meio da gravação: a sessão fica esperando o rollback
        db.add(IntegrationCallLog(direction=None, method="POST", route=URL, durationMs=0))
        with contextlib.suppress(IntegrityError):
            db.flush()
        raise OperationalError("INSERT", {}, Exception("conexão caiu"))

    monkeypatch.setattr(connect_events, "store", broken_store)
    body = json.dumps(launched(10456)).encode()
    answer = TestClient(client.app, raise_server_exceptions=False).post(
        URL, content=body, headers=headers(body)
    )
    assert answer.status_code == 500  # o Connect tenta de novo
    assert [(row.status, row.requestId) for row in rows(db_session)] == [
        (500, "00000000-0000-4000-8000-000000010456")
    ]


def test_a_webhook_race_with_the_feed_is_noted_as_204(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def already_saved(db: Session, envelopes: object, source: str) -> None:
        raise IntegrityError("INSERT", {}, Exception("o feed gravou o mesmo aviso agora"))

    monkeypatch.setattr(connect_events, "store", already_saved)
    body = json.dumps(launched(10457)).encode()
    assert client.post(URL, content=body, headers=headers(body)).status_code == 204
    assert [(row.status, row.requestId) for row in rows(db_session)] == [
        (204, "00000000-0000-4000-8000-000000010457")
    ]


# ---- resumo (make chamadas-connect) ----


def test_the_summary_groups_by_route_and_answer_and_counts_the_errors(db_session: Session) -> None:
    now = datetime.now(UTC)
    events = "/integrations/v1/events"
    for status, failure, ms, hours in [
        (200, None, 40, 1),
        (200, None, 80, 2),
        (None, "tempo_esgotado", 10000, 3),
        (503, None, 20, 30),  # fora das últimas 24 h
    ]:
        db_session.add(
            IntegrationCallLog(
                direction=OUT,
                method="GET",
                route=events,
                status=status,
                failure=failure,
                durationMs=ms,
                attempt=1,
                createdAt=now - timedelta(hours=hours),
            )
        )
    db_session.add(
        IntegrationCallLog(
            direction=IN,
            method="POST",
            route=URL,
            status=204,
            durationMs=5,
            attempt=1,
            createdAt=now,
        )
    )
    db_session.commit()
    lines = integration_calls.summary(db_session, now - timedelta(hours=24))
    assert [(line.direction, line.route, line.answer, line.calls) for line in lines] == [
        (OUT, events, "200", 2),
        (OUT, events, "tempo_esgotado", 1),
        (IN, URL, "204", 1),
    ]
    assert (lines[0].average_ms, lines[0].slowest_ms) == (60, 80)
    text = integration_calls.report(lines, 24)
    assert text.startswith("Chamadas da integração com o P+ Connect nas últimas 24 h")
    assert "saída    GET" in text and "entrada  POST" in text
    assert text.endswith("Com erro (sem resposta, 4xx ou 5xx): 1 de 4")
    assert integration_calls.report([], 6).endswith("Nenhuma chamada registrada.")
    # mais de 7 dias: avisa que as leituras que deram certo já saíram
    assert "ficam só 7 dias" in integration_calls.report(lines, 24 * 30)
    assert "ficam só 7 dias" not in integration_calls.report(lines, 24 * 7)


def test_the_report_lists_the_last_failures_with_the_request_id(db_session: Session) -> None:
    now = datetime.now(UTC)
    payments = "/integrations/v1/payments"
    for status, failure, request_id, minutes in [
        (201, None, "req-ok", 1),  # deu certo: não entra
        (409, None, "req-recusa", 2),
        (None, "tempo_esgotado", "req-lento", 3),
        (503, None, "req-velho", 60 * 30),  # fora da janela
    ]:
        db_session.add(
            IntegrationCallLog(
                direction=OUT,
                method="POST",
                route=payments,
                status=status,
                failure=failure,
                durationMs=10,
                requestId=request_id,
                attempt=1,
                createdAt=now - timedelta(minutes=minutes),
            )
        )
    db_session.add(
        IntegrationCallLog(
            direction=IN,
            method="POST",
            route=URL,
            status=401,
            durationMs=1,
            attempt=1,
            createdAt=now,
        )
    )
    db_session.commit()
    since = now - timedelta(hours=24)
    failures = integration_calls.recent_failures(db_session, since)
    assert [(f.answer, f.request_id) for f in failures] == [
        ("401", None),  # aviso recusado antes de ler: sem eventId
        ("409", "req-recusa"),
        ("tempo_esgotado", "req-lento"),
    ]
    assert integration_calls.recent_failures(db_session, since, limit=1)[0].answer == "401"
    text = integration_calls.report(integration_calls.summary(db_session, since), 24, failures)
    assert "Últimas falhas" in text
    assert "req-recusa" in text and "req-lento" in text
    assert "req-ok" not in text and "req-velho" not in text


def test_the_script_reads_only_and_refuses_a_window_beyond_90_days(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(connect_calls, "SessionLocal", lambda: db_session)
    integration_calls.write([call()], lambda: db_session)
    assert connect_calls.main(["--horas", "6"]) == 0
    out = capsys.readouterr().out
    assert "nas últimas 6 h" in out and "/integrations/v1/events" in out
    assert connect_calls.main(["--horas", "3000"]) == 2
    assert "HORAS vai de 1 a 2160" in capsys.readouterr().out
