"""Confirmar baixa (spec comprovantes-e-baixa): a única hora em que um comprovante vira pagamento.

Ordem: relê no Connect os itens das pessoas, trava o projeto, refaz a conciliação e grava, numa
transação só, a alocação (comprovante → item), o pedido de baixa e, se o PDF veio de um
lançamento, as baixas dele. Só depois da transação os pedidos vão ao Connect.
"""

import logging
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.pix import has_cpf_or_pix_key
from core.text import format_brl
from models.connect_payable_item import ConnectPayableItem
from models.connect_reconciliation import ConnectReconciliationDiff
from models.payable import Payable, PayableItem, PayablePayment
from models.project_ref import ProjectRef
from models.receipt import PaymentReceipt, PaymentRequest, ReceiptAllocation, ReceiptBatch
from models.reference import PaymentMethod
from models.user import User
from services import batches, connect_reconcile, connect_sync, payments, period_lock
from services import payable as payable_service
from services.connect_gateway import ConnectGateway, ConnectWritesOff
from services.connect_payroll import ADVANCE
from services.payable import PayableConflict, PayableInvalid

logger = logging.getLogger(__name__)

ZERO = Decimal("0")


class ConfirmConflict(Exception):
    """Outro envio pagou um dos Pix no mesmo instante."""


class DivergenceNotFound(Exception):
    """Não há baixa recusada nem diferença da conferência com essa referência."""


def _mark_people_paid(
    db: Session, payable: Payable, paid: list[PaymentReceipt], advance_parts: dict[int, Decimal]
) -> None:
    """Quem do lançamento foi pago pelos Pix desta confirmação. A parte de cada Pix que pagou
    adiantamento consome a linha "Adiantamento" da pessoa; o resto consome as outras linhas dela,
    da mais antiga à mais nova. A que não fecha fica a pagar."""
    totals: dict[tuple[int, bool], Decimal] = {}
    days: dict[int, date] = {}
    for receipt in paid:
        person = receipt.connect_interviewer_id
        if person is None:
            continue
        advance = advance_parts.get(receipt.id, ZERO)
        for is_advance, part in ((True, advance), (False, Decimal(receipt.amount or 0) - advance)):
            if part:
                totals[(person, is_advance)] = totals.get((person, is_advance), ZERO) + part
        day = receipt.paidOn or payable_service.today()
        days[person] = max(days.get(person, day), day)
    for (person, is_advance), total in totals.items():
        kind = func.coalesce(PayableItem.documentType, "")
        items = (
            db.query(PayableItem)
            .filter(
                PayableItem.payable_id == payable.id,
                PayableItem.connect_interviewer_id == person,
                PayableItem.paidOn.is_(None),
                kind == ADVANCE if is_advance else kind != ADVANCE,
            )
            .order_by(PayableItem.id)
            .all()
        )
        for item in items:
            if total < Decimal(item.amount):
                break
            item.paidOn = days[person]
            total -= Decimal(item.amount)


def _payable_payments(
    db: Session,
    batch: ReceiptBatch,
    paid: list[PaymentReceipt],
    user: User,
    bank_account_id: int | None,
    payment_method_id: int | None,
    advance_parts: dict[int, Decimal],
) -> None:
    """As baixas do lançamento de onde o PDF veio: uma por Pix, com o ID da transação."""
    if not paid or batch.payable_id is None:
        return
    payable = payable_service._get(db, batch.payable_id, lock=True)
    if payable.canceledAt is not None:
        raise payable_service.PayableConflict("Conta cancelada não recebe baixa")
    if bank_account_id is None or payment_method_id is None:
        raise payable_service.PayableInvalid("Escolha a conta bancária e a forma de pagamento")
    account = payable_service._bank_account(db, bank_account_id, payable.company_id)
    payable_service._active(db, PaymentMethod, payment_method_id, "Forma de pagamento")
    total = sum((Decimal(r.amount or 0) for r in paid), ZERO)
    pending = payable_service.pending_amount(payable)
    if total > pending:
        raise payable_service.PayableConflict(
            f"O valor passa do saldo pendente ({format_brl(pending)})"
        )
    for receipt in paid:
        period_lock.ensure_open(db, payable.company_id, receipt.paidOn or payable_service.today())
        # o mesmo Pix não paga duas vezes: nem se alguém já deu baixa nele à mão
        if receipt.e2eId and payable_service._transaction_used(db, receipt.e2eId):
            raise payable_service.PayableConflict(
                "Esse ID de transação já foi usado em outra baixa"
            )
        db.add(
            PayablePayment(
                payable_id=payable.id,
                paidOn=receipt.paidOn or payable_service.today(),
                amount=receipt.amount,
                bank_account_id=account.id,
                payment_method_id=payment_method_id,
                transactionId=receipt.e2eId,
                note="Pix lido do comprovante",
                created_by_user_id=user.id,
            )
        )
    _mark_people_paid(db, payable, paid, advance_parts)
    payable_service.audit(
        db,
        payable,
        user,
        f"Baixa de {format_brl(total)} por comprovante Pix ({len(paid)} Pix, {account.label})",
    )


def confirm_batch(
    db: Session,
    connect: ConnectGateway,
    batch: ReceiptBatch,
    user: User,
    bank_account_id: int | None = None,
    payment_method_id: int | None = None,
) -> dict[str, object]:
    if batch.status == "confirmado":
        raise batches.BatchAlreadyConfirmed
    if not connect.writes_enabled:
        # antes da virada (ADR 0031): nada fica pago só do lado do Financeiro
        raise ConnectWritesOff
    if (
        db.query(batches.ReceiptBatchPart).filter_by(batch_id=batch.id).count()
        < batch.partsExpected
    ):
        raise batches.PartsMissing

    project = db.get(ProjectRef, batch.project_ref_id)
    assert project is not None
    people = {
        row[0]
        for row in db.query(PaymentReceipt.connect_interviewer_id).filter(
            PaymentReceipt.batch_id == batch.id,
            PaymentReceipt.group == batches.GROUP_IN_PROJECT,
            PaymentReceipt.status == "pendente",
            PaymentReceipt.connect_interviewer_id.isnot(None),
        )
    }
    # relê no Connect antes de travar: chamada HTTP nunca fica dentro da transação
    connect_sync.sync_items(db, connect, project, people)

    if batches._lock_batch(db, batch) is None:
        db.rollback()
        raise batches.BatchNotFound
    if batch.status == "confirmado":
        db.rollback()
        raise batches.BatchAlreadyConfirmed

    receipts = (
        db.query(PaymentReceipt)
        .filter(PaymentReceipt.batch_id == batch.id)
        .order_by(PaymentReceipt.page, PaymentReceipt.id)
        .populate_existing()
        .all()
    )
    reconciliation, paid_elsewhere = batches.reconcile_batch(db, batch, receipts)
    for receipt in receipts:
        if receipt.id in paid_elsewhere:
            receipt.group = batches.GROUP_DUPLICATE

    paid: list[PaymentReceipt] = []
    advance_parts: dict[int, Decimal] = {}  # quanto de cada Pix pagou adiantamento
    items_paid = 0
    total = ZERO
    for receipt in receipts:
        result = reconciliation.get(receipt.id)
        if result is None or result.status != "bate":
            continue
        items = (
            db.query(ConnectPayableItem)
            .filter(ConnectPayableItem.id.in_(result.item_ids))
            .order_by(ConnectPayableItem.id)
            .all()
        )
        # regra do valor exato: nunca existe resto nem pagamento parcial
        assert sum((Decimal(i.amount) for i in items), ZERO) == Decimal(receipt.amount or 0)
        advance_parts[receipt.id] = sum(
            (Decimal(i.amount) for i in items if i.kind == "adiantamento"), ZERO
        )
        for item in items:
            db.add(
                ReceiptAllocation(
                    receipt_id=receipt.id, payable_item_id=item.id, amount=item.amount
                )
            )
        receipt.status = "pago"
        request = PaymentRequest(receipt_id=receipt.id, paymentRef=f"fin-pay-{receipt.id:06d}")
        db.add(request)
        paid.append(receipt)
        items_paid += len(items)
        total += Decimal(receipt.amount or 0)

    _payable_payments(db, batch, paid, user, bank_account_id, payment_method_id, advance_parts)
    batch.status = "confirmado"
    batch.confirmed_by_user_id = user.id
    batch.confirmedAt = datetime.now(UTC)
    try:
        db.commit()
    except IntegrityError as exc:  # o mesmo Pix ou item pago por outro envio ao mesmo tempo
        db.rollback()
        raise ConfirmConflict from exc

    request_ids = [
        r.id
        for r in db.query(PaymentRequest).filter(
            PaymentRequest.receipt_id.in_([p.id for p in paid] or [0])
        )
    ]
    try:
        payments.dispatch(db, connect, request_ids)
    except Exception:  # o pedido já está gravado: a próxima rodada reenvia
        logger.exception("Falha ao enviar a baixa do lote %s ao Connect", batch.id)
        db.rollback()

    states = [
        row[0]
        for row in db.query(PaymentRequest.status).filter(PaymentRequest.id.in_(request_ids or [0]))
    ]
    return {
        "paidReceipts": len(paid),
        "paidItems": items_paid,
        "paidTotal": total,
        "awaitingConnect": sum(s in (payments.PENDING, payments.SENT) for s in states),
        "refused": sum(s == payments.REFUSED for s in states),
    }


def divergences(db: Session, project_id: int | None = None) -> list[dict[str, object]]:
    """Pedidos que o Connect recusou e, depois deles, as diferenças da conferência diária com o
    Connect (fase 2): ficam aqui para uma pessoa decidir. Nada é corrigido sozinho. O resolvido
    continua na lista, com quem marcou e o que foi feito."""
    query = (
        db.query(PaymentRequest, PaymentReceipt, ReceiptBatch, ProjectRef, User.name)
        .join(PaymentReceipt, PaymentReceipt.id == PaymentRequest.receipt_id)
        .join(ReceiptBatch, ReceiptBatch.id == PaymentReceipt.batch_id)
        .join(ProjectRef, ProjectRef.id == ReceiptBatch.project_ref_id)
        .outerjoin(User, User.id == PaymentRequest.resolved_by_id)
        .filter(PaymentRequest.status == payments.REFUSED)
    )
    if project_id is not None:
        query = query.filter(ReceiptBatch.project_ref_id == project_id)
    rows = query.order_by(PaymentRequest.id.desc()).all()
    refused: list[dict[str, object]] = [
        {
            "kind": "baixa",
            "paymentRef": request.paymentRef,
            "projectId": project.id,
            "projectTitle": project.title,
            "batchId": batch.id,
            "receiptId": receipt.id,
            "page": receipt.page,
            "keyMasked": receipt.payeeKeyMasked,
            "amount": receipt.amount,
            "paidOn": receipt.paidOn,
            "code": request.lastError,
            "message": payments.refusal_message(request.lastError),
            "resolvedAt": request.resolvedAt,
            "resolvedBy": resolver,
            "resolutionNote": request.resolutionNote,
        }
        for request, receipt, batch, project, resolver in rows
    ]
    return refused + connect_reconcile.divergences(db, project_id)


def resolve_divergence(db: Session, payment_ref: str, note: str, user: User) -> None:
    """Marca a divergência como resolvida, com o que foi feito. Só registra: o pagamento, a reserva
    das entrevistas e o espelho continuam como estão, e nada é reenviado ao Connect."""
    request: PaymentRequest | ConnectReconciliationDiff | None
    if payment_ref.startswith(connect_reconcile.REF_PREFIX):
        request = connect_reconcile.open_for_update(db, payment_ref)
    else:
        request = (
            db.query(PaymentRequest)
            .filter(
                PaymentRequest.paymentRef == payment_ref,
                PaymentRequest.status == payments.REFUSED,
            )
            .with_for_update()
            .first()
        )
    if request is None:
        raise DivergenceNotFound
    if request.resolvedAt is not None:
        raise PayableConflict("Essa divergência já foi marcada como resolvida")
    clean = note.strip()
    if not clean:
        raise PayableInvalid("Diga o que foi feito")
    if has_cpf_or_pix_key(clean):
        # a nota fica guardada e aparece para todos que veem a tela: nunca CPF nem chave Pix
        raise PayableInvalid(
            "Não escreva CPF nem chave Pix no que foi feito: eles não são guardados"
        )
    request.resolvedAt = datetime.now(UTC)
    request.resolved_by_id = user.id
    request.resolutionNote = clean[:500]
    db.commit()
