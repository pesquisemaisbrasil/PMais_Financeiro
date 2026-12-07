"""Tarefas em segundo plano da API: o envio das baixas ao Connect, a busca dos projetos que mudaram
no Connect (`CONNECT_PROJECTS_SYNC_SECONDS`, ADR 0031), seguida da folha do Connect em Contas a
pagar (`services/connect_payroll.py`), e a busca dos feriados.

Liga com `PAYMENT_DISPATCH_SECONDS` maior que zero (padrão: desligado). A cada intervalo, envia
os pedidos de baixa que ficaram em `pendente_envio` ou `enviada` e, na mesma rodada, os pedidos
para desfazer baixa (fase 4, `services/reversals.py`). É seguro com mais de uma instância no ar:
cada pedido leva o mesmo Idempotency-Key, então o Connect nunca paga nem desfaz duas vezes.
shortcut: um laço dentro da API, sem fila; vira processo próprio se o volume crescer.

A busca dos feriados (ADR 0024) liga com `HOLIDAYS_SYNC_HOURS` maior que zero: espera o feriados.dev
subir e carregar os dados, e depois busca o ano de hoje e o próximo a cada intervalo.

Os eventos do Connect (fase 2, `services/connect_events.py`) ligam com `CONNECT_FEED_SECONDS` maior
que zero ou com `CONNECT_WEBHOOK_SECRET`: a cada `EVENTS_TICK` segundos a API relê o que os avisos
guardados apontam e, a cada `CONNECT_FEED_SECONDS` (e na subida), lê o feed antes. A leitura
completa do dia termina com a conferência do espelho (`services/connect_reconcile.py`).
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from time import monotonic

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from core.config import (
    CONNECT_FEED_SECONDS,
    CONNECT_PAYROLL_ENABLED,
    CONNECT_PAYROLL_FROM,
    CONNECT_PROJECTS_SYNC_SECONDS,
    CONNECT_WEBHOOK_SECRET,
    HOLIDAYS_SYNC_HOURS,
    PAYMENT_DISPATCH_SECONDS,
)
from db.connection import SessionLocal
from services import (
    connect_events,
    connect_payroll,
    connect_reconcile,
    connect_sync,
    holidays,
    payments,
    reversals,
)
from services.connect_gateway import ConnectGateway, ConnectUnavailable, get_connect

logger = logging.getLogger(__name__)
# o feriados.dev sobe junto com a API e leva um tempo para carregar os dados das cidades
HOLIDAYS_FIRST_DELAY = 90


def run_once(
    connect: ConnectGateway | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> int:
    """Uma rodada. Devolve quantas baixas o Connect aplicou. Nunca levanta: um erro aqui não
    pode derrubar o laço. Os pedidos para desfazer baixa vão depois, com erro próprio: um não
    trava o outro."""
    db = session_factory()
    applied = 0
    try:
        try:
            gateway = connect or get_connect()
        except Exception:
            logger.exception("Falha ao preparar a conexão com o Connect")
            return applied
        try:
            applied = payments.dispatch(db, gateway)
        except Exception:
            logger.exception("Falha na rodada de envio das baixas ao Connect")
            db.rollback()
        try:
            reversals.dispatch(db, gateway)
        except Exception:
            logger.exception("Falha na rodada dos pedidos para desfazer baixa")
            db.rollback()
    finally:
        db.close()
    return applied


async def dispatch_loop(interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        await run_in_threadpool(run_once)


# Uma vez por dia (e na subida da API) a busca lê todos os projetos, não só os que mudaram: o
# projeto que ficou de fora (número que coincidia) entra quando a causa some.
FULL_READ_EVERY = timedelta(hours=24)
_last_full_read: datetime | None = None


def _payroll_round(db: Session, gateway: ConnectGateway, full: bool) -> bool:
    """Uma rodada da folha; diz se ela rodou (leu o Connect e gravou o espelho)."""
    payroll = connect_payroll.sync_payroll(
        db,
        gateway,
        incremental=not full,
        launched_from=CONNECT_PAYROLL_FROM,
        # com o feed ligado, o adiantamento chega pelo evento `advances.changed`; sem ele, ou na
        # leitura completa do dia, relê o `/advances` de todo projeto pronto
        advances=full or CONNECT_FEED_SECONDS <= 0,
    )
    # só números; o que espera cadastro aparece uma vez por dia, não a cada rodada
    waiting = payroll.waiting or payroll.frozen or payroll.held
    if payroll.created or payroll.updated or (full and waiting):
        logger.info(
            "Folha do Connect: %d contas novas, %d mudaram, %d projetos esperando cadastro ou "
            "encerrados, %d contas com baixa ou de mês fechado (não mudam), %d pessoas com o "
            "adiantamento esperando (entrevista de antes do corte sem baixa no Connect)",
            payroll.created,
            payroll.updated,
            payroll.waiting,
            payroll.frozen,
            payroll.held,
        )
    return payroll.ran


def sync_projects_once(
    connect: ConnectGateway | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
    now: datetime | None = None,
    payroll: bool = CONNECT_PAYROLL_ENABLED,
) -> connect_sync.ProjectSync | None:
    """Uma rodada da busca dos projetos que mudaram no Connect (ADR 0031) e, com
    `CONNECT_PAYROLL_ENABLED`, da folha do Connect em Contas a pagar. Nunca levanta: o Connect
    fora do ar ou outra sincronização no mesmo instante só esperam a próxima rodada."""
    global _last_full_read
    moment = now or datetime.now(UTC)
    full = _last_full_read is None or moment - _last_full_read >= FULL_READ_EVERY
    db = session_factory()
    try:
        gateway = connect or get_connect()
        done = connect_sync.sync_projects(db, gateway, incremental=not full)
        if payroll:
            ran = _payroll_round(db, gateway, full)
            if full and ran:
                # a conferência diária: o espelho que a folha acabou de reler contra o Connect
                connect_reconcile.reconcile(db, gateway)
        if full:
            _last_full_read = moment
        return done
    except (ConnectUnavailable, connect_sync.SyncConflict) as exc:
        # esperado de vez em quando (Connect fora do ar, rede ausente, duas rodadas juntas): sem
        # traceback a cada minuto, a próxima rodada tenta de novo
        logger.warning("Busca dos projetos do Connect adiada: %s", type(exc).__name__)
        db.rollback()
        return None
    except Exception:
        logger.exception("Falha na rodada da busca dos projetos do Connect")
        db.rollback()
        return None
    finally:
        db.close()


async def projects_loop(interval: float) -> None:
    while True:
        await run_in_threadpool(sync_projects_once)
        await asyncio.sleep(interval)


# de quantos em quantos segundos tratar os avisos do Connect guardados (webhook e feed)
EVENTS_TICK = 5


def events_once(
    connect: ConnectGateway | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
    feed: bool = False,
    payroll: bool = CONNECT_PAYROLL_ENABLED,
) -> int | None:
    """Uma rodada dos eventos do Connect: com `feed`, lê o feed antes; depois relê o que os avisos
    guardados apontam. Devolve quantos avisos tratou. Nunca levanta: o Connect fora do ar deixa os
    avisos e o cursor do feed como estavam, para a próxima rodada."""
    global _last_full_read
    db = session_factory()
    try:
        gateway = connect or get_connect()
        if feed:
            read = connect_events.read_feed(db, gateway)
            if read.full_check:
                # o Connect já apagou avisos que o Financeiro não leu: a próxima busca dos
                # projetos relê tudo e confere o espelho
                _last_full_read = None
                logger.warning("Feed do Connect com avisos já expurgados: leitura completa")
        return connect_events.process_pending(
            db, gateway, payroll=payroll, launched_from=CONNECT_PAYROLL_FROM
        )
    except (ConnectUnavailable, connect_sync.SyncConflict) as exc:
        logger.warning("Eventos do Connect adiados: %s", type(exc).__name__)
        db.rollback()
        return None
    except Exception:
        logger.exception("Falha na rodada dos eventos do Connect")
        db.rollback()
        return None
    finally:
        db.close()


async def events_loop(feed_seconds: float, tick: float = EVENTS_TICK) -> None:
    last_feed: float | None = None
    while True:
        now = monotonic()
        feed = feed_seconds > 0 and (last_feed is None or now - last_feed >= feed_seconds)
        if feed:
            last_feed = now
        await run_in_threadpool(events_once, feed=feed)
        await asyncio.sleep(tick)


def sync_holidays_once(session_factory: Callable[[], Session] = SessionLocal) -> None:
    """Uma rodada da busca dos feriados. Nunca levanta."""
    db = session_factory()
    try:
        holidays.sync_years(db)
    except Exception:
        logger.exception("Falha na rodada da busca dos feriados")
        db.rollback()
    finally:
        db.close()


async def holidays_loop(hours: float, first_delay: float = HOLIDAYS_FIRST_DELAY) -> None:
    await asyncio.sleep(first_delay)
    while True:
        await run_in_threadpool(sync_holidays_once)
        await asyncio.sleep(hours * 3600)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    tasks = []
    if PAYMENT_DISPATCH_SECONDS > 0:
        tasks.append(asyncio.create_task(dispatch_loop(PAYMENT_DISPATCH_SECONDS)))
    if HOLIDAYS_SYNC_HOURS > 0:
        tasks.append(asyncio.create_task(holidays_loop(HOLIDAYS_SYNC_HOURS)))
    if CONNECT_PROJECTS_SYNC_SECONDS > 0:
        tasks.append(asyncio.create_task(projects_loop(CONNECT_PROJECTS_SYNC_SECONDS)))
    if CONNECT_FEED_SECONDS > 0 or CONNECT_WEBHOOK_SECRET:
        tasks.append(asyncio.create_task(events_loop(CONNECT_FEED_SECONDS)))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
