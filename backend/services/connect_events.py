"""Eventos do P+ Connect (fase 2 da integração, spec integracao-com-o-connect).

O Connect avisa pelo webhook (`api/connect_events.py`), e o Financeiro também lê o feed
`GET /events?after=` a cada `CONNECT_FEED_SECONDS` (e na subida) para pegar o que o webhook não
entregou. Os dois caminhos guardam o aviso uma vez por `eventId` (`inbound_events`). Uma rodada em
segundo plano (`core/dispatcher.py`) relê no Connect o que o aviso aponta, com as mesmas funções da
busca periódica. O aviso nunca monta estado: vale o que a API devolve na releitura, e a regra do
mais novo do espelho (`connectUpdatedAt`) ignora a leitura fora de ordem.

- `interviews.launched`, `interviews.changed` e `advances.changed`: relê a folha do projeto (itens,
  adiantamentos e a conta Do Connect), com a folha ligada.
- `project.changed` e `project.budget.changed`: relê os projetos que mudaram.
- `payment.applied` e `payment.reversed`: confirma o pedido de baixa ou o pedido para desfazer
  (fase 4, services/reversals.py) que esperava resposta (só `GET /payments/{ref}`, sem outro
  POST) e relê a folha do projeto da baixa.
- `interviewer.fiscal_changed` (fase 3) com projeto: relê a situação da nota na folha do projeto,
  com a folha ligada. Sem projeto (a pessoa escolheu NF ou RPA), fica para a leitura completa do
  dia, que relê a nota de todos.
- `interviewer.pix_changed` (fase 3): a conta Do Connect aberta, com a pessoa sem baixa e com a
  planilha de pagamento baixada antes da troca, fica com a planilha desatualizada
  (services/sheet_marks.py): etiqueta, linha no histórico sem o nome e um aviso por conta. O aviso
  guarda o id da pessoa até o expurgo.
- Tipo desconhecido ou versão diferente de 1: guardado como ignorado.

Nenhuma chamada ao Connect com transação aberta. O Connect fora do ar deixa o aviso esperando.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.text import SAO_PAULO_TZ
from models.connect_event import ConnectFeedCursor, InboundEvent
from models.payable import Payable, PayableItem
from models.project_ref import ProjectRef
from models.receipt import PaymentReceipt, PaymentRequest, ReceiptBatch
from schemas.connect_contract import (
    EVENT_DATA,
    AdvancesChangedData,
    EventEnvelope,
    FiscalChangedData,
    InterviewsChangedData,
    InterviewsLaunchedData,
    PaymentEventData,
    PixChangedData,
    ProjectBudgetChangedData,
    ProjectChangedData,
)
from services import connect_payroll, connect_sync, payments, reversals, sheet_marks
from services.connect_gateway import ConnectGateway

logger = logging.getLogger(__name__)

PAYROLL_EVENTS = {"interviews.launched", "interviews.changed", "advances.changed"}
PROJECT_EVENTS = {"project.changed", "project.budget.changed"}
PAYMENT_EVENTS = {"payment.applied", "payment.reversed"}
FISCAL_EVENT = "interviewer.fiscal_changed"
PIX_EVENT = "interviewer.pix_changed"
DONE, IGNORED = "feito", "ignorado"
BATCH = 500  # avisos tratados por rodada
FEED_PAGE = 500  # o máximo do `limit` do feed
FEED_PAGES = 20  # páginas do feed por rodada; o resto fica para a próxima
# o Connect guarda 30 dias de eventos e reenvia por até ~17 h: a deduplicação cobre os dois
KEEP = timedelta(days=35)
CURSOR_ID = 1

_PROJECT_DATA = (
    InterviewsLaunchedData,
    InterviewsChangedData,
    AdvancesChangedData,
    ProjectChangedData,
    ProjectBudgetChangedData,
)


class EventOutOfContract(Exception):
    """O corpo assinado não segue o contrato do evento (`schemas/connect_contract.py`)."""


def parse(body: bytes) -> EventEnvelope:
    """O aviso do webhook conferido pelo contrato. Tipo desconhecido passa (o `v1` só cresce):
    é guardado como ignorado. `from None`: a mensagem do Pydantic traz o valor recebido."""
    try:
        envelope = EventEnvelope.model_validate_json(body)
        model = EVENT_DATA.get(envelope.type)
        if model is not None and envelope.version == 1:
            model.model_validate(envelope.data)
    except ValidationError:
        raise EventOutOfContract from None
    return envelope


def _target(envelope: EventEnvelope) -> tuple[int | None, str | None, int | None]:
    """O projeto do Connect, a baixa ou a pessoa (troca de chave) que o aviso aponta; tudo None =
    nada a fazer."""
    model = EVENT_DATA.get(envelope.type)
    if envelope.version != 1 or model is None:
        return None, None, None
    try:
        data = model.model_validate(envelope.data)
    except ValidationError:
        return None, None, None  # só pelo feed: o webhook já recusou com 422
    if isinstance(data, PaymentEventData):
        return None, data.paymentRef[:64], None
    if isinstance(data, (*_PROJECT_DATA, FiscalChangedData)):
        # a nota sem projeto (NF ou RPA escolhido) fica para a leitura completa do dia
        return data.projectId, None, None
    if isinstance(data, PixChangedData):
        return None, None, data.interviewerId
    return None, None, None


def store(db: Session, envelopes: list[EventEnvelope], source: str) -> int:
    """Guarda os avisos ainda não vistos (por `eventId`) sem fazer o commit: quem chama grava,
    junto com o que mais precisar. Devolve quantos eram novos."""
    if not envelopes:
        return 0
    # comparado do jeito que se guarda (64 caracteres), para o repetido não entrar de novo
    seen = {
        event_id
        for (event_id,) in db.query(InboundEvent.eventId).filter(
            InboundEvent.eventId.in_({e.eventId[:64] for e in envelopes})
        )
    }
    now = datetime.now(UTC)
    new = 0
    for envelope in envelopes:
        event_id = envelope.eventId[:64]
        if event_id in seen:
            continue
        seen.add(event_id)
        project, ref, person = _target(envelope)
        pending = project is not None or ref is not None or person is not None
        db.add(
            InboundEvent(
                eventId=event_id,
                seq=envelope.seq,
                type=envelope.type[:60],
                version=envelope.version,
                occurredAt=envelope.occurredAt,
                connect_project_id=project,
                paymentRef=ref,
                connect_interviewer_id=person,
                source=source,
                processedAt=None if pending else now,
                outcome=None if pending else IGNORED,
            )
        )
        new += 1
    db.flush()
    return new


def _payment_targets(db: Session, refs: set[str]) -> tuple[dict[str, int], list[int]]:
    """Das baixas avisadas, as que saíram daqui: {paymentRef: projeto do Connect} e os pedidos
    que ainda esperam a resposta do Connect."""
    if not refs:
        return {}, []
    rows = (
        db.query(
            PaymentRequest.paymentRef,
            PaymentRequest.id,
            PaymentRequest.status,
            ProjectRef.connect_project_id,
        )
        .join(PaymentReceipt, PaymentReceipt.id == PaymentRequest.receipt_id)
        .join(ReceiptBatch, ReceiptBatch.id == PaymentReceipt.batch_id)
        .join(ProjectRef, ProjectRef.id == ReceiptBatch.project_ref_id)
        .filter(PaymentRequest.paymentRef.in_(refs))
        .all()
    )
    waiting = [rid for _, rid, status, _ in rows if status in (payments.PENDING, payments.SENT)]
    return {ref: int(project) for ref, _, _, project in rows}, waiting


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _mark_pix_changes(db: Session, changes: list[tuple[int, datetime]]) -> int:
    """A chave Pix trocada no Connect depois da planilha de pagamento (fase 3): a conta Do Connect
    aberta, com a pessoa ainda sem baixa, fica com a planilha desatualizada (services/sheet_marks).
    Devolve quantas contas foram marcadas."""
    marked = 0
    for person, changed_at in changes:
        accounts = (
            db.query(Payable)
            .join(PayableItem, PayableItem.payable_id == Payable.id)
            .filter(
                Payable.origin == "connect",
                Payable.canceledAt.is_(None),
                Payable.deletedAt.is_(None),
                Payable.sheetGeneratedAt.isnot(None),
                Payable.sheetGeneratedAt < changed_at,
                PayableItem.connect_interviewer_id == person,
                PayableItem.paidOn.is_(None),
            )
            .distinct()
            .all()
        )
        for payable in accounts:
            local = changed_at.astimezone(SAO_PAULO_TZ)
            marked += sheet_marks.mark_outdated(
                db,
                payable,
                changed_at,
                f"Uma chave Pix desta conta foi trocada no P+ Connect em {local:%d/%m/%Y %H:%M}, "
                "depois da planilha de pagamento: baixe a planilha de novo e pague só quem ainda "
                "não recebeu",
                "Uma chave Pix desta conta foi trocada no P+ Connect depois da planilha. Baixe a "
                "planilha de novo e pague só quem ainda não recebeu.",
            )
    return marked


def process_pending(
    db: Session, connect: ConnectGateway, *, payroll: bool, launched_from: date | None
) -> int:
    """Uma rodada dos avisos guardados: relê no Connect o que eles apontam e os marca como
    tratados. Devolve quantos tratou. O Connect fora do ar levanta e deixa todos esperando."""
    pending = (
        db.query(InboundEvent)
        .filter(InboundEvent.processedAt.is_(None))
        .order_by(InboundEvent.seq)
        .limit(BATCH)
        .all()
    )
    if not pending:
        db.rollback()
        return 0
    refs = {e.paymentRef for e in pending if e.type in PAYMENT_EVENTS and e.paymentRef}
    paid_here, waiting = _payment_targets(db, refs)
    fiscal = {
        int(e.connect_project_id)
        for e in pending
        if e.type == FISCAL_EVENT and e.connect_project_id is not None
    }
    projects = {int(e.connect_project_id) for e in pending if e.type in PAYROLL_EVENTS} | fiscal
    projects |= set(paid_here.values())
    reread_projects = any(e.type in PROJECT_EVENTS for e in pending)
    done, ignored = [], []
    for event in pending:
        if (
            event.type in PROJECT_EVENTS
            or (event.type in PAYROLL_EVENTS and payroll)
            or (event.type == FISCAL_EVENT and payroll)
            or event.type == PIX_EVENT
            or event.paymentRef in paid_here
        ):
            done.append(event.id)
        else:
            ignored.append(event.id)
    # só banco, sem chamada ao Connect: a marca da chave trocada entra nesta mesma transação
    _mark_pix_changes(
        db,
        [
            (int(e.connect_interviewer_id), _as_utc(e.occurredAt))
            for e in pending
            if e.type == PIX_EVENT and e.connect_interviewer_id is not None
        ],
    )
    db.commit()  # nada de chamada ao Connect com transação aberta

    if reread_projects:
        connect_sync.sync_projects(db, connect, incremental=True)
    if waiting:
        payments.resolve(db, connect, waiting)
    undone = {e.paymentRef for e in pending if e.type == "payment.reversed" and e.paymentRef}
    if undone:
        reversals.resolve(db, connect, undone)
    if payroll and projects:
        connect_payroll.sync_payroll(
            db,
            connect,
            incremental=True,
            launched_from=launched_from,
            only=projects,
            fiscal_for=fiscal,
        )

    now = datetime.now(UTC)
    for ids, outcome in ((done, DONE), (ignored, IGNORED)):
        if ids:
            db.query(InboundEvent).filter(InboundEvent.id.in_(ids)).update(
                {InboundEvent.processedAt: now, InboundEvent.outcome: outcome},
                synchronize_session=False,
            )
    _purge(db)  # também aqui: com o feed desligado, só esta rodada roda
    db.commit()
    return len(pending)


@dataclass
class FeedRound:
    """O que uma leitura do feed fez, para o log (só números)."""

    stored: int = 0  # avisos novos (os que o webhook já trouxe não contam)
    # o expurgo de 30 dias do Connect apagou avisos que o feed não leu: reler tudo
    full_check: bool = False


def read_feed(db: Session, connect: ConnectGateway) -> FeedRound:
    """Lê o feed desde o cursor, guarda os avisos novos com a mesma deduplicação do webhook e
    avança o cursor na mesma transação. O Connect fora do ar levanta: o cursor fica onde estava."""
    result = FeedRound()
    row = db.get(ConnectFeedCursor, CURSOR_ID)
    cursor = int(row.seq) if row else 0
    db.commit()  # nada de chamada ao Connect com transação aberta
    for _ in range(FEED_PAGES):
        page = connect.events_page(after=cursor, limit=FEED_PAGE)
        # o próximo esperado é cursor + 1; o `seq` pode ter lacuna, então só o menor guardado
        # acima disso prova que algo sumiu antes de ser lido
        if page.oldestAvailableSeq is not None and page.oldestAvailableSeq > cursor + 1:
            result.full_check = True
            cursor = page.oldestAvailableSeq - 1
        try:
            # o `store` grava (flush) já aqui: a corrida com o webhook pode aparecer nele
            result.stored += store(db, page.items, "feed")
            cursor = max([cursor, *(item.seq for item in page.items)])
            row = db.get(ConnectFeedCursor, CURSOR_ID)
            if row is None:
                row = ConnectFeedCursor(id=CURSOR_ID, seq=0)
                db.add(row)
            row.seq = cursor
            row.readAt = datetime.now(UTC)
            _purge(db)
            db.commit()
        except IntegrityError as exc:
            # o webhook (ou outra instância) gravou o mesmo aviso agora: a próxima leitura segue
            db.rollback()
            raise connect_sync.SyncConflict from exc
        if not page.items:
            break
    return result


def _purge(db: Session) -> None:
    """Os avisos tratados há mais de 35 dias saem: já não podem chegar de novo."""
    db.query(InboundEvent).filter(
        InboundEvent.processedAt.isnot(None),
        InboundEvent.processedAt < datetime.now(UTC) - KEEP,
    ).delete(synchronize_session=False)
