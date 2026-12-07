"""Desfazer baixa pelo Connect (fase 4 da integração; Q4 decidida em 05/11, contrato 4.7).

Uma baixa que o Connect aplicou só se desfaz lá: `POST /payments/{ref}/reversal`. O pedido é
gravado antes (`payment_reversals`) e enviado depois, fora da transação, com `reversalRef` como
Idempotency-Key, no mesmo padrão da baixa (services/payments.py). Só a resposta do Connect desfaz
a baixa aqui:

- o pedido de baixa fica "desfeita"; o comprovante fica "desfeito" no `wrong_match` (o ID do Pix
  fica livre, como no Connect) e "devolvido" no `bank_reversal` (o dinheiro voltou: o mesmo Pix
  nunca mais paga);
- a alocação ganha `reversedAt` e os itens voltam a "a pagar" no espelho;
- a baixa da conta Do Connect vira estorno (`wrong_match`) ou Pix devolvido (`bank_reversal`), no
  dia mandado ao Connect, e a pessoa volta a "a pagar" na conta. Mês fechado aqui nesse meio
  tempo: o estorno é lançado quando o mês reabre (`retry_closed_month`).

Regra provisória até a Vivi responder a Q71 (07/12): só admin desfaz, com o código do
autenticador; sem segunda aprovação. O estorno à mão da baixa que o Connect aplicou (ou pode ter
aplicado) é recusado: ele não desfaria nada lá. A baixa que o Connect recusou se estorna aqui,
como antes.
"""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.document import valid_cnpj
from core.pix import has_cpf_or_pix_key
from core.text import format_brl, format_date_br
from models.connect_payable_item import ConnectPayableItem
from models.payable import Payable, PayableItem, PayablePayment
from models.receipt import (
    PaymentReceipt,
    PaymentRequest,
    PaymentReversal,
    ReceiptAllocation,
    ReceiptBatch,
)
from models.user import User
from schemas.payable import PaymentReverse
from services import confirmation, payments
from services import payable as payable_service
from services.connect_gateway import (
    ConnectGateway,
    ConnectRefused,
    ConnectTimeout,
    ConnectUnavailable,
    ConnectWritesOff,
)
from services.notifications import notify_finance
from services.payable import PayableConflict, PayableInvalid, PayableNotFound

logger = logging.getLogger(__name__)

PENDING = payments.PENDING
SENT = payments.SENT
APPLIED = payments.APPLIED
REFUSED = payments.REFUSED
# o pedido de baixa e o comprovante depois que o Connect desfez
UNDONE_REQUEST = "desfeita"
UNDONE_RECEIPT = "desfeito"
# o banco devolveu o Pix: o comprovante não paga mais nada, e o ID continua usado
RETURNED_RECEIPT = "devolvido"
UNDONE_RECEIPTS = (UNDONE_RECEIPT, RETURNED_RECEIPT)
# 409 `idempotency_conflict`: o Connect ainda está tratando o mesmo pedido (a resposta se perdeu)
IN_PROGRESS = "in_progress"
# o despachante só reenvia o pedido "enviada" depois disso: antes, a rota ainda pode estar nele
RESEND_AFTER = timedelta(minutes=2)
# depois de tantos "em andamento" seguidos, é um pedido diferente com a mesma chave: recusa
IN_PROGRESS_LIMIT = 5

BANK_REVERSAL = "bank_reversal"
WRONG_MATCH = "wrong_match"
REASONS = {
    BANK_REVERSAL: "O banco devolveu o Pix",
    WRONG_MATCH: "Baixa na pessoa ou nas entrevistas erradas",
}
REFUSAL_MESSAGES = {
    "not_reversible": "O Connect diz que essa baixa não pode ser desfeita",
    "not_found": "O Connect não conhece essa baixa",
    "validation_error": "O pedido para desfazer saiu fora do formato do Connect",
    "idempotency_conflict": "O Connect já tem um pedido diferente com essa mesma referência",
}

NOT_APPLIED = "Só uma baixa que o Connect já aplicou pode ser desfeita"
ALREADY_OPEN = "Já existe um pedido para desfazer essa baixa"
NO_NOTE = "Conte em poucas palavras o que aconteceu"
PERSONAL_NOTE = "A observação vai para o Connect: tire dela CPF, CNPJ, e-mail, telefone e chave Pix"
BAD_DATE = "A data precisa estar entre o dia do Pix e hoje"
CLOSED_LATER = "periodo_fechado"
CLOSED_LATER_TEXT = (
    "Desfeita no Connect, mas o mês da baixa está fechado aqui: ao reabrir o mês, o estorno é "
    "lançado sozinho"
)
# CNPJ é chave Pix (e dado pessoal do entrevistador MEI): a observação vai ao Connect
_CNPJ_IN_TEXT = re.compile(
    r"(?<![0-9A-Za-z])[0-9A-Z]{2}\.?[0-9A-Z]{3}\.?[0-9A-Z]{3}/?[0-9A-Z]{4}-?\d{2}(?!\d)"
)


class ReversalNotFound(Exception):
    """Não há baixa do Connect com essa referência."""


@dataclass(frozen=True)
class ReversalData:
    reason: str
    note: str
    # bank_reversal: o dia em que o dinheiro voltou; wrong_match: hoje
    reversed_on: date | None = None


def refusal_message(code: str | None) -> str:
    if code == CLOSED_LATER:
        return CLOSED_LATER_TEXT
    return REFUSAL_MESSAGES.get(code or "", "O Connect recusou desfazer a baixa")


# ---- Ligação entre a baixa do Connect e a baixa da conta ----


def linked_payment(
    db: Session, receipt: PaymentReceipt, lock: bool = True
) -> tuple[Payable, PayablePayment] | None:
    """A baixa da conta Do Connect que este Pix fez (confirmation._payable_payments): mesma conta
    do envio e mesmo ID da transação, ainda não estornada. None se o PDF não veio de uma conta."""
    batch = db.get(ReceiptBatch, receipt.batch_id)
    if batch is None or batch.payable_id is None or not receipt.e2eId:
        return None
    payable = payable_service._get(db, batch.payable_id, lock=lock)
    undone = payable_service.reversed_ids(payable)
    key = receipt.e2eId.strip().upper()
    for payment in sorted(payable.payments, key=lambda p: p.id):
        if (
            payment.kind == "pagamento"
            and payment.id not in undone
            and (payment.transactionId or "").strip().upper() == key
        ):
            return payable, payment
    return None


def payment_states(db: Session, payable: Payable) -> dict[int, dict[str, object]]:
    """Para a aba Baixas da conta Do Connect: de cada baixa feita por comprovante, a referência no
    Connect, o estado da baixa lá e o do último pedido para desfazer. A baixa estornada casa com o
    comprovante desfeito; a que vale, com o pago (o mesmo Pix pode pagar de novo depois de um
    `wrong_match`)."""
    if payable.origin != "connect":
        return {}
    rows = (
        db.query(PaymentReceipt, PaymentRequest)
        .join(ReceiptBatch, ReceiptBatch.id == PaymentReceipt.batch_id)
        .join(PaymentRequest, PaymentRequest.receipt_id == PaymentReceipt.id)
        .filter(ReceiptBatch.payable_id == payable.id, PaymentReceipt.e2eId.isnot(None))
        .order_by(PaymentReceipt.id)
        .all()
    )
    if not rows:
        return {}
    last: dict[int, PaymentReversal] = {}
    for reversal in (
        db.query(PaymentReversal)
        .filter(PaymentReversal.request_id.in_([r.id for _, r in rows]))
        .order_by(PaymentReversal.id)
    ):
        last[reversal.request_id] = reversal
    undone = payable_service.reversed_ids(payable)
    states: dict[int, dict[str, object]] = {}
    taken: set[int] = set()
    matched: dict[int, tuple[PaymentReceipt, PaymentRequest]] = {}
    live = [
        p
        for p in sorted(payable.payments, key=lambda p: p.id)
        if p.kind == "pagamento" and p.transactionId
    ]

    def match(key: str, wanted: tuple[str, ...]) -> tuple[PaymentReceipt, PaymentRequest] | None:
        for receipt, request in rows:
            if (
                receipt.id not in taken
                and (receipt.e2eId or "").strip().upper() == key
                and receipt.status in wanted
            ):
                taken.add(receipt.id)
                return receipt, request
        return None

    # a baixa estornada casa com o comprovante desfeito; a que vale, com o pago. Sobrou baixa que
    # vale sem par: o Connect desfez com o mês fechado aqui, e o comprovante já está desfeito
    for wanted_undone in (True, False):
        for payment in live:
            if (payment.id in undone) != wanted_undone:
                continue
            key = (payment.transactionId or "").strip().upper()
            found = match(key, UNDONE_RECEIPTS if wanted_undone else ("pago",))
            if found:
                matched[payment.id] = found
    for payment in live:
        if payment.id not in matched and payment.id not in undone:
            found = match((payment.transactionId or "").strip().upper(), UNDONE_RECEIPTS)
            if found:
                matched[payment.id] = found
    for payment in live:
        if payment.id not in matched:
            continue
        receipt, request = matched[payment.id]
        reversal = last.get(request.id)
        states[payment.id] = {
            "connectRef": request.paymentRef,
            "connectStatus": request.status,
            "reversalStatus": reversal.status if reversal else None,
            "reversalMessage": (
                refusal_message(reversal.lastError)
                if reversal and (reversal.status == REFUSED or reversal.lastError == CLOSED_LATER)
                else None
            ),
            "canUndo": request.status == APPLIED
            and (reversal is None or reversal.status == REFUSED),
        }
    return states


# ---- Pedir ----


def local_reverse_block(db: Session, payable: Payable, payment_id: int) -> str | None:
    """Por que o estorno daqui não vale para esta baixa da conta Do Connect (None: vale). A baixa
    que o Connect aplicou (ou ainda pode aplicar) só se desfaz lá; a que ele recusou, ou sem
    pedido, se estorna aqui como antes."""
    state = payment_states(db, payable).get(payment_id)
    if state is None or state["connectStatus"] == REFUSED:
        return None
    if state["connectStatus"] == UNDONE_REQUEST:
        return CLOSED_LATER_TEXT
    return payable_service.CONNECT_REVERSE_DETAIL


def _payment_request(db: Session, payment_ref: str, lock: bool) -> PaymentRequest:
    query = db.query(PaymentRequest).filter(PaymentRequest.paymentRef == payment_ref)
    if lock:
        query = query.with_for_update().populate_existing()
    request = query.one_or_none()
    if request is None:
        raise ReversalNotFound
    return request


def _check(data: ReversalData, receipt: PaymentReceipt) -> tuple[str, date]:
    if data.reason not in REASONS:
        raise PayableInvalid("Escolha o motivo")
    note = " ".join(data.note.split())
    if not note:
        raise PayableInvalid(NO_NOTE)
    if len(note) > 255:
        raise PayableInvalid("A observação pode ter até 255 caracteres")
    if has_cpf_or_pix_key(note) or any(
        valid_cnpj(re.sub(r"[./-]", "", found.group())) for found in _CNPJ_IN_TEXT.finditer(note)
    ):
        raise PayableInvalid(PERSONAL_NOTE)
    on = payable_service.today()
    if data.reason == BANK_REVERSAL:
        if data.reversed_on is None:
            raise PayableInvalid("Informe o dia em que o dinheiro voltou")
        on = data.reversed_on
    if (receipt.paidOn is not None and on < receipt.paidOn) or on > payable_service.today():
        raise PayableInvalid(BAD_DATE)
    return note, on


@dataclass
class _Checked:
    request: PaymentRequest
    receipt: PaymentReceipt
    note: str
    on: date
    linked: tuple[Payable, PayablePayment] | None


def check_request(
    db: Session, payment_ref: str, data: ReversalData, lock: bool = False
) -> _Checked:
    """O que recusa o pedido para desfazer. A rota chama antes do código do autenticador, para
    não gastar o código num dado errado; o pedido confere de novo, com a trava. Recusa também o
    que o estorno da conta recusaria depois: mês fechado no dia do Pix ou no da volta."""
    request = _payment_request(db, payment_ref, lock)
    if request.status != APPLIED:
        raise PayableConflict(NOT_APPLIED)
    receipt = db.get(PaymentReceipt, request.receipt_id)
    assert receipt is not None
    note, on = _check(data, receipt)
    if (
        db.query(PaymentReversal.id)
        .filter(PaymentReversal.request_id == request.id, PaymentReversal.status != REFUSED)
        .first()
        is not None
    ):
        raise PayableConflict(ALREADY_OPEN)
    linked = linked_payment(db, receipt, lock=lock)
    if linked is not None:
        payable, payment = linked
        payable_service._period_open(db, payable.company_id, payment.paidOn)
        payable_service._period_open(db, payable.company_id, on)
    return _Checked(request, receipt, note, on, linked)


def request_reversal(
    db: Session, payment_ref: str, data: ReversalData, user: User
) -> PaymentReversal:
    """Grava o pedido para desfazer, sem falar com o Connect (o envio é `dispatch`)."""
    checked = check_request(db, payment_ref, data, lock=True)
    request, receipt, note, on, linked = (
        checked.request,
        checked.receipt,
        checked.note,
        checked.on,
        checked.linked,
    )
    reversal = PaymentReversal(
        request_id=request.id,
        # a referência definitiva usa o id, que só existe depois do flush
        reversalRef=f"tmp-{uuid4().hex}",
        reason=data.reason,
        note=note,
        reversedOn=on,
        requested_by_id=user.id,
        status=PENDING,
    )
    db.add(reversal)
    db.flush()
    reversal.reversalRef = f"fin-rev-{reversal.id:06d}"
    if linked is not None:
        amount = format_brl(Decimal(receipt.amount or 0))
        payable_service.audit(
            db,
            linked[0],
            user,
            f"Pediu ao P+ Connect para desfazer a baixa de {amount}"
            f" de {format_date_br(receipt.paidOn or on)}: {REASONS[data.reason]}",
        )
    return reversal


# ---- Enviar ----


def _reversed_at(connect: ConnectGateway, payment_ref: str) -> datetime | None:
    """O Connect já desfez essa baixa? (`GET /payments/{ref}` com `status: reversed`)"""
    state = connect.get_payment(payment_ref)
    if state is None or state.status != "reversed":
        return None
    return state.reversed_at or datetime.now(UTC)


def _mine(db: Session, reversal_id: int, attempt: int) -> PaymentReversal | None:
    """O pedido, travado, se ainda está na tentativa `attempt` ("enviada"): outra rodada ou o
    aviso do Connect podem ter resolvido nesse meio tempo, e aí nada se grava por cima."""
    reversal = (
        db.query(PaymentReversal)
        .filter(PaymentReversal.id == reversal_id)
        .with_for_update()
        .populate_existing()
        .one_or_none()
    )
    if reversal is None or reversal.status != SENT or reversal.attempts != attempt:
        db.commit()
        return None
    return reversal


def _settle(db: Session, reversal_id: int, attempt: int, status: str, error: str) -> None:
    reversal = _mine(db, reversal_id, attempt)
    if reversal is None:
        return
    reversal.status = status
    reversal.lastError = error
    db.commit()


def _refuse(db: Session, reversal_id: int, attempt: int, code: str) -> None:
    reversal = _mine(db, reversal_id, attempt)
    if reversal is None:
        return
    reversal.status = REFUSED
    reversal.lastError = code[:255]
    notify_finance(
        db,
        "reversal_refused",
        "O Connect recusou desfazer uma baixa",
        refusal_message(code),
        "/contas-a-pagar",
    )
    db.commit()


def _send(db: Session, connect: ConnectGateway, reversal_id: int) -> None:
    # trava e confere: a rota e o despachante não mandam o mesmo pedido juntos
    reversal = (
        db.query(PaymentReversal)
        .filter(PaymentReversal.id == reversal_id, PaymentReversal.status.in_([PENDING, SENT]))
        .with_for_update(skip_locked=True)
        .populate_existing()
        .one_or_none()
    )
    if reversal is None:
        db.commit()
        return
    request = db.get(PaymentRequest, reversal.request_id)
    assert request is not None
    payment_ref = request.paymentRef
    call = {
        "idempotency_key": reversal.reversalRef,
        "reason": reversal.reason,
        "reversed_on": reversal.reversedOn,
        "note": reversal.note,
        "confirmed_by_user_id": reversal.requested_by_id,
    }
    in_progress = reversal.lastError == IN_PROGRESS
    reversal.status = SENT
    reversal.attempts += 1
    reversal.sentAt = datetime.now(UTC)
    attempt = reversal.attempts
    db.commit()  # marcado como enviado antes da chamada

    try:
        try:
            done_at: datetime | None = connect.reverse_payment(payment_ref, **call).reversed_at
        except ConnectTimeout:
            # a resposta não voltou: vê se o Connect desfez; se não, reenvia com a mesma chave
            done_at = _reversed_at(connect, payment_ref) or (
                connect.reverse_payment(payment_ref, **call).reversed_at
            )
        except ConnectRefused:
            # antes de gravar uma recusa, confere: com a chave vencida (24 h) o `not_reversible`
            # pode ser o nosso pedido já aplicado, e o "em andamento" pode ter terminado
            done_at = _reversed_at(connect, payment_ref)
            if done_at is None:
                raise
    except ConnectRefused as refused:
        if refused.code == "idempotency_conflict" and (
            not in_progress or attempt < IN_PROGRESS_LIMIT
        ):
            # o mesmo pedido ainda em andamento lá: fica "enviada", e a rodada confere de novo
            _settle(db, reversal_id, attempt, SENT, IN_PROGRESS)
            return
        _refuse(db, reversal_id, attempt, refused.code)
        return
    except ConnectTimeout:
        # nem o reenvio respondeu: fica "enviada", e a próxima rodada confere e reenvia com a
        # mesma chave
        _settle(db, reversal_id, attempt, SENT, "timeout")
        return
    except (ConnectUnavailable, ConnectWritesOff):
        # volta para a fila: a baixa continua valendo até o Connect responder
        _settle(db, reversal_id, attempt, PENDING, "unavailable")
        return
    apply(db, reversal_id, done_at)


def dispatch(db: Session, connect: ConnectGateway, reversal_ids: list[int] | None = None) -> int:
    """Envia os pedidos para desfazer que ainda esperam. Devolve quantos o Connect desfez agora."""
    if reversal_ids is None:
        retry_closed_month(db)  # a rodada também lança o estorno do mês que reabriu
    if not connect.writes_enabled:
        return 0  # antes da virada (ADR 0031)
    query = db.query(PaymentReversal.id, PaymentReversal.status, PaymentReversal.sentAt).filter(
        PaymentReversal.status.in_([PENDING, SENT])
    )
    if reversal_ids is not None:
        query = query.filter(PaymentReversal.id.in_(reversal_ids))
    now = datetime.now(UTC)
    waiting = []
    for reversal_id, state, sent_at in query.order_by(PaymentReversal.id).all():
        if sent_at is not None and sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=UTC)
        # o "enviada" recente ainda pode estar no meio do envio da rota: espera a próxima rodada
        if reversal_ids is None and state == SENT and sent_at and now - sent_at < RESEND_AFTER:
            continue
        waiting.append(int(reversal_id))
    db.commit()
    done = 0
    for reversal_id in waiting:
        _send(db, connect, reversal_id)
        saved = db.get(PaymentReversal, reversal_id)
        done += saved is not None and saved.status == APPLIED
    return done


def resolve(db: Session, connect: ConnectGateway, payment_refs: set[str]) -> int:
    """O aviso `payment.reversed` do Connect: o pedido para desfazer que esperava resposta é
    conferido em `GET /payments/{ref}` e aplicado se o Connect desfez. Nunca reenvia."""
    if not connect.writes_enabled or not payment_refs:
        return 0
    # o último pedido de cada baixa, mesmo o recusado: um "em andamento" lido como recusa pode ter
    # terminado lá, e o Connect é quem diz se desfez
    last: dict[str, int] = {}
    for reversal_id, ref in (
        db.query(PaymentReversal.id, PaymentRequest.paymentRef)
        .join(PaymentRequest, PaymentRequest.id == PaymentReversal.request_id)
        .filter(
            PaymentRequest.paymentRef.in_(payment_refs),
            PaymentRequest.status == APPLIED,
            PaymentReversal.status.in_([PENDING, SENT, REFUSED]),
        )
        .order_by(PaymentReversal.id)
    ):
        last[str(ref)] = int(reversal_id)
    waiting = [(reversal_id, ref) for ref, reversal_id in last.items()]
    db.commit()  # nada de chamada ao Connect com transação aberta
    done = 0
    for reversal_id, ref in waiting:
        reversed_at = _reversed_at(connect, ref)
        if reversed_at is not None and apply(db, reversal_id, reversed_at):
            done += 1
    return done


# ---- Aplicar o que o Connect desfez ----


def _reopen_people(db: Session, payable: Payable, person: int | None) -> None:
    """A pessoa do Pix desfeito volta a "a pagar" na conta, e o que ela ainda tem de Pix pago na
    conta é distribuído de novo nas linhas dela, como na confirmação."""
    if person is None:
        return
    for line in db.query(PayableItem).filter(
        PayableItem.payable_id == payable.id, PayableItem.connect_interviewer_id == person
    ):
        line.paidOn = None
    db.flush()  # a distribuição abaixo procura as linhas sem dia de pagamento
    still_paid = (
        db.query(PaymentReceipt)
        .join(ReceiptBatch, ReceiptBatch.id == PaymentReceipt.batch_id)
        .filter(
            ReceiptBatch.payable_id == payable.id,
            PaymentReceipt.connect_interviewer_id == person,
            PaymentReceipt.status == "pago",
        )
        .order_by(PaymentReceipt.id)
        .all()
    )
    advance_parts: dict[int, Decimal] = {}
    for receipt_id, part in (
        db.query(ReceiptAllocation.receipt_id, func.sum(ReceiptAllocation.amount))
        .join(ConnectPayableItem, ConnectPayableItem.id == ReceiptAllocation.payable_item_id)
        .filter(
            ReceiptAllocation.receipt_id.in_([r.id for r in still_paid] or [0]),
            ReceiptAllocation.reversedAt.is_(None),
            ConnectPayableItem.kind == "adiantamento",
        )
        .group_by(ReceiptAllocation.receipt_id)
    ):
        advance_parts[int(receipt_id)] = Decimal(part)
    confirmation._mark_people_paid(db, payable, still_paid, advance_parts)


def _undo_payable(
    db: Session,
    reversal: PaymentReversal,
    receipt: PaymentReceipt,
    user: User,
    warn: bool = True,
) -> None:
    """A baixa da conta vira estorno ou Pix devolvido, no dia mandado ao Connect. Mês fechado no
    meio do caminho: o Connect já desfez, então isso não volta atrás; o pedido fica marcado e o
    estorno é lançado quando o mês reabre (`retry_closed_month`)."""
    linked = linked_payment(db, receipt)
    if linked is None:
        return
    payable, payment = linked
    kind: Literal["estorno", "devolucao"] = (
        "devolucao" if reversal.reason == BANK_REVERSAL else "estorno"
    )
    reason = f"Desfeita no P+ Connect ({REASONS[reversal.reason]}): {reversal.note}"
    try:
        with db.begin_nested():
            payable_service._reverse(
                db,
                payable,
                payment.id,
                PaymentReverse(kind=kind, reason=reason[:500], on=reversal.reversedOn),
                user,
                from_connect=True,
            )
            _reopen_people(db, payable, receipt.connect_interviewer_id)
    except (PayableConflict, PayableInvalid, PayableNotFound):
        reversal.lastError = CLOSED_LATER
        if warn:
            notify_finance(
                db,
                "reversal_period_closed",
                "Baixa desfeita no Connect com o mês fechado aqui",
                f"A baixa de {format_brl(Decimal(receipt.amount or 0))} foi desfeita no P+ "
                f"Connect, mas o mês está fechado na conta {payable.description}: ao reabrir o "
                "mês, o estorno é lançado sozinho",
                "/contas-a-pagar",
            )


def retry_closed_month(db: Session) -> int:
    """Desfeita no Connect com o mês fechado aqui: tenta de novo lançar o estorno (ao reabrir o
    mês e a cada rodada do despachante). Devolve quantos lançou."""
    ids = [
        int(row[0])
        for row in db.query(PaymentReversal.id)
        .filter(PaymentReversal.status == APPLIED, PaymentReversal.lastError == CLOSED_LATER)
        .order_by(PaymentReversal.id)
    ]
    done = 0
    for reversal_id in ids:
        reversal = (
            db.query(PaymentReversal)
            .filter(
                PaymentReversal.id == reversal_id,
                PaymentReversal.status == APPLIED,
                PaymentReversal.lastError == CLOSED_LATER,
            )
            .with_for_update()
            .populate_existing()
            .one_or_none()
        )
        if reversal is None:
            continue
        request = db.get(PaymentRequest, reversal.request_id)
        receipt = db.get(PaymentReceipt, request.receipt_id) if request else None
        user = db.get(User, reversal.requested_by_id)
        if receipt is None or user is None:
            continue
        reversal.lastError = None
        _undo_payable(db, reversal, receipt, user, warn=False)
        if reversal.lastError is None:
            done += 1
            notify_finance(
                db,
                "reversal_applied",
                "Estorno lançado depois de reabrir o mês",
                f"A baixa de {format_brl(Decimal(receipt.amount or 0))} que o P+ Connect desfez "
                "foi estornada aqui",
                "/contas-a-pagar",
            )
        db.commit()
    db.commit()
    return done


def apply(db: Session, reversal_id: int, reversed_at: datetime | None) -> bool:
    """O Connect desfez: aplica aqui uma vez só (o despachante e o aviso podem chegar juntos).
    Devolve se aplicou agora."""
    reversal = (
        db.query(PaymentReversal)
        .filter(PaymentReversal.id == reversal_id)
        .with_for_update()
        .populate_existing()
        .one_or_none()
    )
    if reversal is None or reversal.status == APPLIED:
        db.commit()
        return False
    when = reversed_at or datetime.now(UTC)
    request = db.get(PaymentRequest, reversal.request_id)
    assert request is not None
    if request.status != APPLIED:
        # outro pedido da mesma baixa já foi aplicado: nada a desfazer de novo
        db.commit()
        return False
    receipt = db.get(PaymentReceipt, request.receipt_id)
    assert receipt is not None
    user = db.get(User, reversal.requested_by_id)
    assert user is not None
    reversal.status = APPLIED
    reversal.appliedAt = when
    reversal.lastError = None
    request.status = UNDONE_REQUEST
    receipt.status = RETURNED_RECEIPT if reversal.reason == BANK_REVERSAL else UNDONE_RECEIPT
    for allocation in (
        db.query(ReceiptAllocation)
        .filter(ReceiptAllocation.receipt_id == receipt.id, ReceiptAllocation.reversedAt.is_(None))
        .all()
    ):
        allocation.reversedAt = when
        item = db.get(ConnectPayableItem, allocation.payable_item_id)
        if item is not None and item.status == "pago":
            item.status = "a_pagar"
            item.paidOn = None
    _undo_payable(db, reversal, receipt, user)
    notify_finance(
        db,
        "reversal_applied",
        "Baixa desfeita no Connect",
        f"A baixa de {format_brl(Decimal(receipt.amount or 0))} de "
        f"{format_date_br(receipt.paidOn or reversal.reversedOn)} foi desfeita: as entrevistas "
        "voltaram a ficar a pagar",
        "/contas-a-pagar",
    )
    db.commit()
    logger.info("Baixa %s desfeita no Connect (pedido %s)", request.paymentRef, reversal.id)
    return True
