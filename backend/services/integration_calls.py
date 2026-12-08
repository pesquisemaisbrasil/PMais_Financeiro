"""Registro das chamadas da integração com o P+ Connect (fase 5, `integration_call_logs`).

O cliente HTTP (`services/connect_http.py`) anota cada tentativa que faz ao Connect, e o webhook
(`api/connect_events.py`) anota cada aviso que chega. Fica a direção, o método, a rota no modelo
(todo trecho do caminho fora da lista conhecida vira `{id}`), o HTTP ou o tipo da falha, a duração
e o `requestId`. Corpo, parâmetros, token e cabeçalhos nunca entram.

O registro nunca derruba a integração: se ele falha, a chamada segue e só um aviso vai para o log.
A tentativa da API vai para uma fila (`enqueue`), e uma thread só grava, em lote, com uma conexão
por vez: a chamada não espera o banco, não usa conexão das requisições e não segura a trava do
token. A mesma thread apaga, de hora em hora, as leituras que deram certo de mais de 7 dias e o
resto de mais de 90 dias. O webhook grava na sessão da própria requisição (`add`).

O resumo das últimas horas (`make chamadas-connect`, `scripts/connect_calls.py`) sai de `summary`,
`recent_failures` e `report`.
"""

import logging
import queue
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import requests
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from core.text import SAO_PAULO_TZ
from db.connection import SessionLocal
from models.integration_call_log import IntegrationCallLog

logger = logging.getLogger(__name__)

OUT = "saida"
IN = "entrada"
KEEP = timedelta(days=90)
# a folha relê cada projeto a cada minuto: as leituras que deram certo são a maior parte das linhas
# e só servem para a conta das últimas horas (~1.440 × projetos por dia)
KEEP_READS = timedelta(days=7)
PURGE_EVERY_SECONDS = 3600.0
QUEUE_MAX = 10_000
BATCH = 500
MAX_ROUTE = 120
MAX_REQUEST_ID = 64

# Os trechos fixos dos caminhos do contrato. Qualquer outro (id de projeto, `paymentRef`, um texto
# inesperado) vira `{id}`: assim nenhum valor do caminho vai para a tabela.
KNOWN_SEGMENTS = frozenset(
    {
        "advances",
        "balances",
        "budget",
        "connect-events",
        "events",
        "fiscal-status",
        "integrations",
        "interviewers",
        "oauth",
        "payables",
        "payment-data",
        "payment-sheet",
        "payments",
        "pix-key-matches",
        "projects",
        "reversal",
        "token",
        "v1",
        "with-pix",
    }
)

NO_CONNECTION = "sem_conexao"
TIMED_OUT = "tempo_esgotado"
NETWORK_ERROR = "erro_de_rede"


@dataclass(frozen=True)
class Call:
    direction: str
    method: str
    route: str
    status: int | None
    failure: str | None
    duration_ms: int
    request_id: str | None
    attempt: int = 1
    at: datetime | None = None  # quando a tentativa terminou; sem ela, a hora da gravação


def route_template(path: str) -> str:
    """O caminho sem query e sem ids: `/integrations/v1/payments/fin-pay-000001/reversal` vira
    `/integrations/v1/payments/{id}/reversal`."""
    parts = urlsplit(path).path.split("/")
    route = "/".join(part if part in KNOWN_SEGMENTS or not part else "{id}" for part in parts)
    return route[:MAX_ROUTE]


def failure_of(exc: BaseException) -> str:
    """A falha sem resposta, em poucas palavras (nunca a mensagem, que traz o endereço).

    Só `sem_conexao` garante que o pedido não saiu. Com `tempo_esgotado` e `erro_de_rede` (a
    conexão caiu no meio), um POST pode ter sido aplicado no Connect: o `_post` trata como
    resposta incerta e confere depois.
    """
    if isinstance(exc, requests.ConnectTimeout):
        return NO_CONNECTION  # nem chegou a conectar
    if isinstance(exc, requests.Timeout):
        return TIMED_OUT  # conectou, mas a resposta não veio a tempo
    return NETWORK_ERROR


def elapsed_ms(started: float) -> int:
    return max(0, round((time.monotonic() - started) * 1000))


_last_purge: float | None = None
_purge_lock = threading.Lock()


def _purge_due() -> bool:
    global _last_purge
    with _purge_lock:
        now = time.monotonic()
        if _last_purge is not None and now - _last_purge < PURGE_EVERY_SECONDS:
            return False
        _last_purge = now
        return True


def purge(db: Session) -> int:
    """Apaga as leituras que deram certo de mais de 7 dias e as outras chamadas de mais de 90.
    Devolve quantas saíram."""
    log = IntegrationCallLog
    now = datetime.now(UTC)
    old = db.query(log).filter(log.createdAt < now - KEEP).delete(synchronize_session=False)
    reads = (
        db.query(log)
        .filter(log.createdAt < now - KEEP_READS, log.method == "GET", log.status < 400)
        .delete(synchronize_session=False)
    )
    return old + reads


def add(db: Session, call: Call) -> None:
    """Põe a chamada na sessão; quem chama faz o commit."""
    db.add(
        IntegrationCallLog(
            direction=call.direction,
            method=call.method,
            route=call.route[:MAX_ROUTE],
            status=call.status,
            failure=call.failure,
            durationMs=call.duration_ms,
            requestId=(call.request_id or "")[:MAX_REQUEST_ID] or None,
            attempt=call.attempt,
            createdAt=call.at or datetime.now(UTC),
        )
    )


def write(calls: Sequence[Call], session_factory: Callable[[], Session] = SessionLocal) -> None:
    """Grava as chamadas numa sessão própria e, passada uma hora, apaga as velhas numa transação
    à parte (a limpeza que falha não leva as linhas novas). Nunca levanta. Se a gravação falha (o
    banco fora do ar), o lote se perde, com um aviso no log: é registro de operação, e com o banco
    parado a API inteira está parada. Só para a thread e os testes: o `on_call` é `enqueue`."""
    due = _purge_due()
    if not calls and not due:
        return
    try:
        db = session_factory()
    except Exception as exc:
        logger.warning("Não deu para registrar a chamada ao Connect: %s", type(exc).__name__)
        return

    def save() -> None:
        for call in calls:
            add(db, call)

    try:
        if calls:
            _commit(db, save, "registrar a chamada ao Connect")
        if due:
            _commit(db, lambda: purge(db), "apagar as chamadas antigas do registro do Connect")
    finally:
        db.close()


def _commit(db: Session, work: Callable[[], object], what: str) -> None:
    try:
        work()
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Não deu para %s: %s", what, type(exc).__name__)


# ---- a fila e a thread que grava (o `on_call` da API) ----

_queue: "queue.Queue[Call]" = queue.Queue(maxsize=QUEUE_MAX)
_writer: threading.Thread | None = None
_writer_lock = threading.Lock()


def enqueue(call: Call) -> None:
    """Põe a tentativa na fila e volta na hora. Fila cheia (a thread presa, esperando um banco que
    não responde): a tentativa não é anotada, e a chamada segue."""
    _start_writer()
    try:
        _queue.put_nowait(call if call.at else replace(call, at=datetime.now(UTC)))
    except queue.Full:
        logger.warning("Registro das chamadas ao Connect atrasado: uma chamada não foi anotada")


def _start_writer() -> None:
    global _writer
    with _writer_lock:
        if _writer is None or not _writer.is_alive():
            _writer = threading.Thread(
                target=_write_loop, name="registro-chamadas-connect", daemon=True
            )
            _writer.start()


def drain(session_factory: Callable[[], Session] = SessionLocal, wait: float | None = None) -> int:
    """Grava numa sessão só o que está na fila, até `BATCH`. `wait`: quanto esperar pela primeira;
    sem nenhuma, faz só a limpeza, se estiver na hora. Devolve quantas gravou."""
    calls: list[Call] = []
    try:
        calls.append(_queue.get(timeout=wait) if wait else _queue.get_nowait())
    except queue.Empty:
        pass
    while calls and len(calls) < BATCH:
        try:
            calls.append(_queue.get_nowait())
        except queue.Empty:
            break
    write(calls, session_factory)
    return len(calls)


def _write_loop() -> None:
    # acorda a cada chamada e, sem nenhuma, de hora em hora (a limpeza roda mesmo sem chamada)
    while True:
        try:
            drain(wait=PURGE_EVERY_SECONDS)
        except Exception as exc:  # a thread nunca para
            logger.warning("Registro das chamadas ao Connect falhou: %s", type(exc).__name__)
            time.sleep(1)


# ---- resumo (make chamadas-connect) ----


@dataclass(frozen=True)
class Line:
    direction: str
    method: str
    route: str
    answer: str  # o HTTP ("204") ou a falha sem resposta ("tempo_esgotado")
    calls: int
    average_ms: int
    slowest_ms: int
    last_at: datetime

    @property
    def failed(self) -> bool:
        return not self.answer.isdigit() or int(self.answer) >= 400


def summary(db: Session, since: datetime) -> list[Line]:
    """As chamadas desde `since`, juntas por direção, rota e resposta: quantas, o tempo médio, a
    mais lenta e a última. Saída antes da entrada."""
    log = IntegrationCallLog
    rows = (
        db.query(
            log.direction,
            log.method,
            log.route,
            log.status,
            log.failure,
            func.count(log.id),
            func.avg(log.durationMs),
            func.max(log.durationMs),
            func.max(log.createdAt),
        )
        .filter(log.createdAt >= since)
        .group_by(log.direction, log.method, log.route, log.status, log.failure)
        .all()
    )
    lines = [
        Line(
            direction,
            method,
            route,
            str(status) if status is not None else (failure or NETWORK_ERROR),
            int(calls),
            round(float(average or 0)),
            int(slowest or 0),
            last_at,
        )
        for direction, method, route, status, failure, calls, average, slowest, last_at in rows
    ]
    return sorted(lines, key=lambda line: (line.direction != OUT, line.route, line.answer))


@dataclass(frozen=True)
class Failure:
    at: datetime
    direction: str
    method: str
    route: str
    answer: str
    request_id: str | None  # na saída, o X-Request-Id; na entrada, o eventId do aviso


RECENT_FAILURES = 10


def recent_failures(db: Session, since: datetime, limit: int = RECENT_FAILURES) -> list[Failure]:
    """As últimas chamadas sem resposta, 4xx ou 5xx desde `since`, da mais nova para a mais velha:
    o `requestId` delas é o que o João procura no log do Connect."""
    log = IntegrationCallLog
    rows = (
        db.query(log)
        .filter(log.createdAt >= since, or_(log.status.is_(None), log.status >= 400))
        .order_by(log.createdAt.desc(), log.id.desc())
        .limit(limit)
        .all()
    )
    return [
        Failure(
            row.createdAt,
            row.direction,
            row.method,
            row.route,
            str(row.status) if row.status is not None else (row.failure or NETWORK_ERROR),
            row.requestId,
        )
        for row in rows
    ]


def _when(value: datetime) -> str:
    aware = value if value.tzinfo else value.replace(tzinfo=UTC)
    return aware.astimezone(SAO_PAULO_TZ).strftime("%d/%m %H:%M")


def _direction(value: str) -> str:
    return "saída" if value == OUT else "entrada"


def _table(rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in rows]


def report(lines: list[Line], hours: int, failures: list[Failure] | None = None) -> str:
    """O resumo em texto, para o terminal do servidor, e as últimas falhas com o `requestId`. Sem
    corpo nem dado pessoal: a tabela não tem."""
    title = f"Chamadas da integração com o P+ Connect nas últimas {hours} h"
    if not lines:
        return "\n".join([title, "", "Nenhuma chamada registrada."])
    header = ("Direção", "Método", "Rota", "Resposta", "Chamadas", "Média", "Mais lenta", "Última")
    text = [title, ""] + _table(
        [header]
        + [
            (
                _direction(line.direction),
                line.method,
                line.route,
                line.answer,
                str(line.calls),
                f"{line.average_ms} ms",
                f"{line.slowest_ms} ms",
                _when(line.last_at),
            )
            for line in lines
        ]
    )
    total = sum(line.calls for line in lines)
    failed = sum(line.calls for line in lines if line.failed)
    text += ["", f"Com erro (sem resposta, 4xx ou 5xx): {failed} de {total}"]
    if timedelta(hours=hours) > KEEP_READS:
        text.append(
            f"As leituras que deram certo ficam só {KEEP_READS.days} dias: as mais antigas não "
            "entram na conta."
        )
    if failures:
        text += ["", f"Últimas falhas (até {RECENT_FAILURES}; procure o Id no log do Connect)"]
        text += _table(
            [("Quando", "Direção", "Método", "Rota", "Resposta", "Id")]
            + [
                (
                    _when(item.at),
                    _direction(item.direction),
                    item.method,
                    item.route,
                    item.answer,
                    item.request_id or "-",
                )
                for item in failures
            ]
        )
    return "\n".join(text)
