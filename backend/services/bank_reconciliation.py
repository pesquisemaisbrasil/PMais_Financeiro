"""Conciliação das linhas do extrato (PF-70, primeira fatia).

Cada linha do extrato é ligada a um lançamento que já tem baixa (e à pessoa dele, quando o
lançamento tem itens), ou marcada como exceção com motivo, e sempre classificada. Saída casa com
conta a pagar e entrada com conta a receber. Desfazer pede motivo e fica no histórico.

Ainda não baixa título em aberto nem cria lançamento a partir da linha, e o Pix devolvido casa só
como exceção: ficam para a próxima fatia.
"""

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from core.crypto import decrypt_payload
from core.text import format_brl
from models.bank_reconciliation import BankReconciliation, BankReconciliationEvent
from models.bank_statement import BankTransaction
from models.payable import Payable, PayableAllocation, PayablePayment
from models.receivable import Receivable, ReceivablePayment
from models.reference import BankAccount
from models.user import User
from schemas.bank_reconciliation import AcceptIn, ReconcileIn
from services import payable as payable_service
from services import period_lock
from services import receivable as receivable_service
from services.payable import PayableConflict, PayableInvalid
from services.records import RecordNotFound

ZERO = Decimal("0")
WINDOW_DAYS = 3
MAX_SUGGESTIONS = 10
# shortcut: o lote olha as 200 pendentes mais antigas do período; com mais, filtre o período
MAX_BULK = 200
CHANGED = "As sugestões mudaram desde que a lista foi aberta. Abra de novo e confira"

CLASSIFICATIONS: dict[str, str] = {
    "incentivo": "Incentivo",
    "adiantamento": "Adiantamento",
    "nf": "Pagamento com NF",
    "rpa": "RPA",
    "sem_nf": "Sem NF",
    "reembolso": "Reembolso",
    "tarifa": "Tarifa",
    "transferencia": "Transferência",
    "recebimento": "Recebimento de cliente",
    "outro": "Outro",
}
# O tipo de documento da pessoa do lançamento já diz como classificar a linha dela.
ITEM_CLASSIFICATION = {
    "Incentivo": "incentivo",
    "NF": "nf",
    "RPA": "rpa",
    "Sem NF": "sem_nf",
    # a linha do adiantamento na conta Do Connect (fase 1, 03/12)
    "Adiantamento": "adiantamento",
}


class TransactionNotFound(Exception):
    """A linha do extrato não existe."""


class TargetNotFound(Exception):
    """O lançamento escolhido não existe."""


def description_of(tx: BankTransaction) -> str:
    """O texto da linha, decifrado só na memória (nunca vai para o log nem para o histórico)."""
    return decrypt_payload(
        tx.description_enc, f"bank_transactions:description:{tx.bank_account_id}:{tx.dedupeKey}"
    )


def _transaction(db: Session, transaction_id: int, lock: bool = False) -> BankTransaction:
    query = db.query(BankTransaction).filter_by(id=transaction_id)
    # com a trava, relê do banco mesmo o que já estava na sessão
    tx = (query.with_for_update().populate_existing() if lock else query).first()
    if tx is None:
        raise TransactionNotFound
    return tx


def _words(text: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return set(re.findall(r"[a-z0-9]{3,}", plain))


def _name_matches(who: str | None, description_words: set[str]) -> bool:
    """O nome da pessoa ou do fornecedor aparece na descrição da linha (que costuma vir cortada)."""
    words = _words(who or "")
    shared = words & description_words
    return bool(shared) and len(shared) >= min(2, len(words))


def _linked_total(
    db: Session, *, payable_id: int | None = None, receivable_id: int | None = None
) -> Decimal:
    """O que as linhas já conciliadas com o lançamento somam."""
    query = db.query(func.coalesce(func.sum(func.abs(BankTransaction.amount)), 0)).join(
        BankReconciliation, BankReconciliation.bank_transaction_id == BankTransaction.id
    )
    if payable_id is not None:
        query = query.filter(BankReconciliation.payable_id == payable_id)
    else:
        query = query.filter(BankReconciliation.receivable_id == receivable_id)
    return Decimal(str(query.scalar()))


def _returned_total(payable: Payable) -> Decimal:
    """O que saiu e voltou (Pix devolvido pelo banco). A linha da saída continua no extrato e
    conciliada, então ela não pode gastar o teto do pagamento feito de novo."""
    amounts = {p.id: p.amount for p in payable.payments}
    return sum(
        (
            amounts[p.reverses_id]
            for p in payable.payments
            if p.kind == "devolucao" and p.reverses_id in amounts
        ),
        Decimal("0"),
    )


def _payable_ceiling(payable: Payable) -> Decimal:
    """O valor do lançamento, com juros, multa e descontos das baixas, mais o que já voltou."""
    return (
        payable_service.pending_amount(payable)
        + payable_service.paid_amount(payable)
        + _returned_total(payable)
    )


def _linked_item_ids(db: Session, payable_id: int) -> set[int]:
    return {
        item_id
        for (item_id,) in db.query(BankReconciliation.payable_item_id).filter(
            BankReconciliation.payable_id == payable_id,
            BankReconciliation.payable_item_id.isnot(None),
        )
    }


def _project_codes(payable: Payable) -> list[str]:
    return [allocation.project.code for allocation in payable.allocations]


def _payable_who(payable: Payable) -> str | None:
    if payable.supplier is not None:
        return payable.supplier.nickname or payable.supplier.name
    return payable.payeeName


def _payable_classification(payable: Payable, item: Any | None) -> str | None:
    if item is not None and item.documentType in ITEM_CLASSIFICATION:
        return ITEM_CLASSIFICATION[item.documentType]
    if payable.origin == "incentivo":
        return "incentivo"
    return "nf" if payable.documentType == "NF" else None


def _score(days: int, named: bool) -> tuple[int, list[str]]:
    reasons = ["valor igual", "mesmo dia" if days == 0 else f"{days} dia(s) de diferença"]
    score = 100 - 15 * days
    if named:
        score += 30
        reasons.append("nome na descrição")
    return score, reasons


def _linked_by_payable(
    db: Session, ids: list[int]
) -> tuple[dict[int, Decimal], dict[int, set[int]]]:
    """De uma vez, para vários lançamentos: o que as linhas conciliadas com cada um somam e as
    pessoas (itens) dele que já têm linha. As contas de `_linked_total` e `_linked_item_ids`."""
    taken: dict[int, set[int]] = defaultdict(set)
    if not ids:
        return {}, taken
    rows = (
        db.query(BankReconciliation.payable_id, func.sum(func.abs(BankTransaction.amount)))
        .join(BankTransaction, BankReconciliation.bank_transaction_id == BankTransaction.id)
        .filter(BankReconciliation.payable_id.in_(ids))
        .group_by(BankReconciliation.payable_id)
    )
    totals = {payable_id: Decimal(str(total)) for payable_id, total in rows}
    items = db.query(BankReconciliation.payable_id, BankReconciliation.payable_item_id).filter(
        BankReconciliation.payable_id.in_(ids), BankReconciliation.payable_item_id.isnot(None)
    )
    for payable_id, item_id in items:
        taken[payable_id].add(item_id)
    return totals, taken


def _linked_by_receivable(db: Session, ids: list[int]) -> dict[int, Decimal]:
    """O mesmo para os títulos a receber: o que as linhas conciliadas com cada um somam."""
    if not ids:
        return {}
    rows = (
        db.query(BankReconciliation.receivable_id, func.sum(func.abs(BankTransaction.amount)))
        .join(BankTransaction, BankReconciliation.bank_transaction_id == BankTransaction.id)
        .filter(BankReconciliation.receivable_id.in_(ids))
        .group_by(BankReconciliation.receivable_id)
    )
    return {receivable_id: Decimal(str(total)) for receivable_id, total in rows}


Hit = Callable[[set[str]], dict[str, Any]]


class _Book:
    """Tudo o que as sugestões das linhas de uma conta precisam, lido de uma vez: as baixas da conta
    entre `low` e `high`, os lançamentos delas (com baixas, itens, ajustes, rateio, fornecedor e
    cliente) e o que já está conciliado com cada um. As regras são as da linha sozinha, que também
    passa por aqui (02/12: com o extrato real do Itaú, 5.178 linhas, a busca uma linha por vez
    passava de 4 minutos e a Conferência ficava vazia)."""

    def __init__(self, db: Session, account_id: int, low: date, high: date) -> None:
        paid_ids = select(PayablePayment.payable_id).where(
            PayablePayment.bank_account_id == account_id,
            PayablePayment.kind == "pagamento",
            PayablePayment.paidOn.between(low, high),
        )
        payables = (
            db.query(Payable)
            .options(
                selectinload(Payable.payments),
                selectinload(Payable.items),
                selectinload(Payable.adjustments),
                selectinload(Payable.allocations).selectinload(PayableAllocation.project),
                selectinload(Payable.supplier),
            )
            .filter(
                Payable.id.in_(paid_ids),
                Payable.deletedAt.is_(None),
                Payable.canceledAt.is_(None),
                Payable.replaced_by_id.is_(None),
            )
            .all()
        )
        self._payable_total, self._taken = _linked_by_payable(db, [p.id for p in payables])
        # As baixas válidas de cada lançamento nesta conta; a janela de cada linha filtra a data.
        self._paid: dict[int, list[PayablePayment]] = {}
        # Pelo valor: só os lançamentos que podem casar com uma linha desse valor (uma pessoa ainda
        # sem linha, ou uma baixa, nesse valor). As regras de cada linha conferem tudo de novo.
        self._payables: dict[Decimal, list[Payable]] = defaultdict(list)
        for payable in payables:
            mine = [
                p
                for p in payable_service._active_payments(payable)
                if p.bank_account_id == account_id
            ]
            self._paid[payable.id] = mine
            taken = self._taken.get(payable.id, set())
            if payable.items:
                values = {i.amount for i in payable.items if i.id not in taken}
            else:
                values = {p.amount for p in mine}
            for value in values:
                self._payables[value].append(payable)

        received_ids = select(ReceivablePayment.receivable_id).where(
            ReceivablePayment.bank_account_id == account_id,
            ReceivablePayment.kind == "recebimento",
            ReceivablePayment.receivedOn.between(low, high),
        )
        receivables = (
            db.query(Receivable)
            .options(
                selectinload(Receivable.payments),
                selectinload(Receivable.adjustments),
                selectinload(Receivable.customer),
                selectinload(Receivable.project),
            )
            .filter(
                Receivable.id.in_(received_ids),
                Receivable.deletedAt.is_(None),
                Receivable.canceledAt.is_(None),
            )
            .all()
        )
        self._receivable_total = _linked_by_receivable(db, [r.id for r in receivables])
        self._received: dict[int, list[ReceivablePayment]] = {}
        self._receivables: dict[Decimal, list[Receivable]] = defaultdict(list)
        for receivable in receivables:
            received = [
                p
                for p in receivable_service._active_receipts(receivable)
                if p.bank_account_id == account_id
            ]
            self._received[receivable.id] = received
            for value in {p.amount for p in received}:
                self._receivables[value].append(receivable)

    def suggest(self, tx: BankTransaction) -> list[dict[str, Any]]:
        """As sugestões de uma linha pendente, da mais provável para a menos provável."""
        amount = abs(tx.amount)
        low = tx.postedOn - timedelta(days=WINDOW_DAYS)
        high = tx.postedOn + timedelta(days=WINDOW_DAYS)
        hits = (
            self._outgoing(tx, amount, low, high)
            if tx.amount < 0
            else self._incoming(tx, amount, low, high)
        )
        if not hits:
            return []
        words = _words(description_of(tx))  # decifrada só quando há com o que comparar
        found = [build(words) for build in hits]
        found.sort(key=lambda s: (-s["score"], s["targetId"], s["itemId"] or 0))
        return found[:MAX_SUGGESTIONS]

    def _outgoing(self, tx: BankTransaction, amount: Decimal, low: date, high: date) -> list[Hit]:
        hits: list[Hit] = []
        for payable in self._payables.get(amount, ()):
            active = [p for p in self._paid[payable.id] if low <= p.paidOn <= high]
            if not active:
                continue
            closest = min(active, key=lambda p: abs((p.paidOn - tx.postedOn).days))
            days = abs((closest.paidOn - tx.postedOn).days)
            if payable.items:
                taken = self._taken.get(payable.id, set())
                choices: list[Any] = [
                    i for i in payable.items if i.id not in taken and i.amount == amount
                ]
            elif any(p.amount == amount for p in active) and (
                self._payable_total.get(payable.id, ZERO) + amount <= _payable_ceiling(payable)
            ):
                choices = [None]
            else:
                choices = []
            hits.extend(
                partial(_payable_suggestion, payable, item, amount, closest.paidOn, days)
                for item in choices
            )
        return hits

    def _incoming(self, tx: BankTransaction, amount: Decimal, low: date, high: date) -> list[Hit]:
        hits: list[Hit] = []
        for receivable in self._receivables.get(amount, ()):
            active = [p for p in self._received[receivable.id] if low <= p.receivedOn <= high]
            if not active or not any(p.amount == amount for p in active):
                continue
            linked = self._receivable_total.get(receivable.id, ZERO)
            if linked + amount > receivable_service.net_amount(receivable):
                continue
            closest = min(active, key=lambda p: abs((p.receivedOn - tx.postedOn).days))
            days = abs((closest.receivedOn - tx.postedOn).days)
            hits.append(
                partial(_receivable_suggestion, receivable, amount, closest.receivedOn, days)
            )
        return hits


def _payable_suggestion(
    payable: Payable, item: Any | None, amount: Decimal, paid_on: date, days: int, words: set[str]
) -> dict[str, Any]:
    who = item.name if item is not None else _payable_who(payable)
    named = _name_matches(who, words)
    score, reasons = _score(days, named)
    return {
        "targetKind": "payable",
        "targetId": payable.id,
        "itemId": item.id if item is not None else None,
        "description": payable.description,
        "who": who,
        "projectCodes": _project_codes(payable),
        "amount": amount,
        "paidOn": paid_on,
        "score": score,
        "reasons": reasons,
        "days": days,
        "named": named,
        "classification": _payable_classification(payable, item),
        "nfNumber": item.invoiceNumber if item is not None else payable.documentNumber,
        "nfIssuedOn": item.invoiceDate if item is not None else payable.documentDate,
    }


def _receivable_suggestion(
    receivable: Receivable, amount: Decimal, received_on: date, days: int, words: set[str]
) -> dict[str, Any]:
    who = receivable.customer.nickname if receivable.customer else None
    named = _name_matches(who, words)
    score, reasons = _score(days, named)
    return {
        "targetKind": "receivable",
        "targetId": receivable.id,
        "itemId": None,
        "description": receivable.description,
        "who": who,
        "projectCodes": [receivable.project.code] if receivable.project else [],
        "amount": amount,
        "paidOn": received_on,
        "score": score,
        "reasons": reasons,
        "days": days,
        "named": named,
        "classification": "nf" if receivable.documentType == "NF" else "recebimento",
        "nfNumber": receivable.documentNumber,
        "nfIssuedOn": receivable.documentDate,
    }


def _suggest_all(db: Session, lines: list[BankTransaction]) -> dict[int, list[dict[str, Any]]]:
    """As sugestões de várias linhas pendentes, com uma leitura só por conta."""
    by_account: dict[int, list[BankTransaction]] = defaultdict(list)
    for tx in lines:
        by_account[tx.bank_account_id].append(tx)
    reach = timedelta(days=WINDOW_DAYS)
    found: dict[int, list[dict[str, Any]]] = {}
    for account_id, group in by_account.items():
        low = min(tx.postedOn for tx in group) - reach
        high = max(tx.postedOn for tx in group) + reach
        book = _Book(db, account_id, low, high)
        found.update({tx.id: book.suggest(tx) for tx in group})
    return found


def suggestions(db: Session, transaction_id: int) -> list[dict[str, Any]]:
    """Lançamentos com baixa na mesma conta, no mesmo valor e até 3 dias da linha, do mais provável
    ao menos provável. Valor igual é obrigatório: valor diferente é divergência para revisão."""
    tx = _transaction(db, transaction_id)
    if db.query(BankReconciliation.id).filter_by(bank_transaction_id=tx.id).first():
        return []
    return _suggest_all(db, [tx])[tx.id]


def _strong(found: list[dict[str, Any]]) -> dict[str, Any] | None:
    """A sugestão segura, que dá para aceitar em lote: um lançamento sozinho na frente, no mesmo dia
    ou com o nome na descrição, já com a classificação (e a nota, se for pagamento com NF)."""
    if not found:
        return None
    best = found[0]
    if len(found) > 1 and found[1]["score"] >= best["score"]:
        return None
    if best["days"] != 0 and not best["named"]:
        return None
    if best["classification"] is None:
        return None
    if best["classification"] == "nf" and not (best["nfNumber"] and best["nfIssuedOn"]):
        return None
    return best


def _target(suggestion: dict[str, Any]) -> tuple[str, int, int | None]:
    return suggestion["targetKind"], suggestion["targetId"], suggestion["itemId"]


def attach_suggestion_counts(db: Session, items: list[dict[str, Any]]) -> None:
    """Quantas sugestões tem cada linha pendente da lista (para o selo "Sugestão" ou "Sem par")."""
    pending = [item["id"] for item in items if item.get("reconciliation") is None]
    lines = db.query(BankTransaction).filter(BankTransaction.id.in_(pending)).all()
    counts = {tx_id: len(found) for tx_id, found in _suggest_all(db, lines).items()}
    for item in items:
        item["suggestionCount"] = counts.get(item["id"], 0)


def strong_suggestions(
    db: Session, account_id: int, start: date | None, end: date | None
) -> list[dict[str, Any]]:
    """As linhas pendentes da conta (no período) com sugestão segura, da mais antiga para a mais
    nova. Lançamento que seria a resposta de duas linhas não entra: aí quem decide é a pessoa. Linha
    de mês fechado também não."""
    account = db.get(BankAccount, account_id)
    if account is None:
        raise RecordNotFound
    done = select(BankReconciliation.bank_transaction_id)
    # Um lançamento casa com linhas até WINDOW_DAYS antes ou depois dele: a linha que disputa o
    # lançamento de uma linha do período está, no máximo, a 2 × WINDOW_DAYS do período.
    reach = timedelta(days=2 * WINDOW_DAYS)
    query = db.query(BankTransaction).filter(
        BankTransaction.bank_account_id == account_id, BankTransaction.id.not_in(done)
    )
    if start:
        query = query.filter(BankTransaction.postedOn >= start - reach)
    if end:
        query = query.filter(BankTransaction.postedOn <= end + reach)
    window = query.order_by(BankTransaction.postedOn, BankTransaction.id).all()
    candidates = _suggest_all(db, window)
    # Lançamento que serviria a duas linhas fica de fora, mesmo que a outra linha não seja segura
    # ou esteja fora do período: aí quem decide é a pessoa (Ajuste de 30/11, revisão de 01/12).
    claimed = Counter(
        target for found in candidates.values() for target in {_target(s) for s in found}
    )
    in_period = [
        tx
        for tx in window
        if (start is None or tx.postedOn >= start) and (end is None or tx.postedOn <= end)
    ]
    found: list[dict[str, Any]] = []
    closed: dict[str, bool] = {}  # mês fechado da empresa da conta: uma consulta por mês
    for tx in in_period[:MAX_BULK]:
        month = tx.postedOn.strftime("%Y-%m")
        if month not in closed:
            closed[month] = period_lock.is_closed(db, account.company_id, tx.postedOn)
        if closed[month]:
            continue
        best = _strong(candidates[tx.id])
        if best is None or claimed[_target(best)] != 1:
            continue
        found.append(
            {
                "transactionId": tx.id,
                "postedOn": tx.postedOn,
                "description": description_of(tx),
                "amount": tx.amount,
                "suggestion": best,
            }
        )
    return found


def accept_suggestions(db: Session, account_id: int, data: AcceptIn, user: User) -> int:
    """Concilia de uma vez as sugestões seguras que a pessoa conferiu. Tudo ou nada: se uma delas
    mudou (outra pessoa conciliou, a baixa mudou), nada é gravado. A classificação e a nota são as
    do lançamento, nunca as que vierem da tela."""
    current = {
        item["transactionId"]: item["suggestion"]
        for item in strong_suggestions(db, account_id, data.start, data.end)
    }
    # O que foi lido para montar as sugestões pode mudar até a trava: tudo é relido depois dela.
    db.expire_all()
    # Trava todas as linhas escolhidas, em ordem, antes de qualquer lançamento: duas conciliações ao
    # mesmo tempo nunca esperam uma pela outra em ordem trocada (deadlock).
    chosen_ids = sorted({chosen.transactionId for chosen in data.items})
    db.query(BankTransaction).filter(BankTransaction.id.in_(chosen_ids)).order_by(
        BankTransaction.id
    ).with_for_update().all()
    for chosen in data.items:
        suggestion = current.pop(chosen.transactionId, None)
        target = (chosen.targetKind, chosen.targetId, chosen.itemId)
        if suggestion is None or _target(suggestion) != target:
            raise PayableConflict(CHANGED)
        _reconcile(
            db,
            chosen.transactionId,
            ReconcileIn(
                targetKind=chosen.targetKind,
                targetId=chosen.targetId,
                itemId=chosen.itemId,
                classification=suggestion["classification"],
                nfNumber=suggestion["nfNumber"],
                nfIssuedOn=suggestion["nfIssuedOn"],
            ),
            user,
        )
        db.flush()  # a próxima linha precisa enxergar o que esta ligou
    db.commit()
    return len(data.items)


def _period_open(db: Session, tx: BankTransaction) -> None:
    """Linha de um mês já fechado da empresa não se concilia nem se desfaz."""
    account = db.get(BankAccount, tx.bank_account_id)
    if account is not None:
        period_lock.ensure_open(db, account.company_id, tx.postedOn)


def _event(db: Session, tx: BankTransaction, user: User, text: str) -> None:
    db.add(BankReconciliationEvent(bank_transaction_id=tx.id, user_id=user.id, text=text[:500]))


def _classification(value: str | None) -> str | None:
    """A classificação escolhida, se veio uma; recusa a que não existe."""
    key = (value or "").strip()
    if key and key not in CLASSIFICATIONS:
        raise PayableInvalid("Classificação inválida")
    return key or None


def reconcile(db: Session, transaction_id: int, data: Any, user: User) -> None:
    """Liga a linha ao lançamento (e à pessoa). Tudo ou nada: uma recusa não deixa nada gravado."""
    _reconcile(db, transaction_id, data, user)
    db.commit()


def _reconcile(db: Session, transaction_id: int, data: Any, user: User) -> None:
    """A ligação sem o commit, para a conciliação de uma linha e para o lote."""
    tx = _transaction(db, transaction_id, lock=True)
    _period_open(db, tx)
    if db.query(BankReconciliation.id).filter_by(bank_transaction_id=tx.id).first():
        raise PayableConflict("Essa linha já foi conciliada")
    classification = _classification(data.classification)
    if classification is None:
        raise PayableInvalid("Escolha a classificação da linha")
    number = (data.nfNumber or "").strip() or None
    if classification == "nf" and (number is None or data.nfIssuedOn is None):
        raise PayableInvalid("Pagamento com NF pede o número e a data de emissão da nota")
    outgoing = tx.amount < 0
    if outgoing and data.targetKind != "payable":
        raise PayableConflict("Essa linha é uma saída: concilie com uma conta a pagar")
    if not outgoing and data.targetKind != "receivable":
        raise PayableConflict("Essa linha é uma entrada: concilie com uma conta a receber")
    amount = abs(tx.amount)
    account = db.get(BankAccount, tx.bank_account_id)
    link: dict[str, Any] = {}
    if data.targetKind == "payable":
        link = _link_payable(db, tx, account, data, amount)
    else:
        link = _link_receivable(db, tx, account, data.targetId, amount)
    db.add(
        BankReconciliation(
            bank_transaction_id=tx.id,
            kind="lancamento",
            classification=classification,
            nfNumber=number if classification == "nf" else None,
            nfIssuedOn=data.nfIssuedOn if classification == "nf" else None,
            reconciled_by_id=user.id,
            **link,
        )
    )
    where = "conta a pagar" if data.targetKind == "payable" else "conta a receber"
    _event(
        db,
        tx,
        user,
        f"Conciliou {format_brl(amount)} com a {where} #{data.targetId} "
        f"({CLASSIFICATIONS[classification]})",
    )


def _link_payable(
    db: Session, tx: BankTransaction, account: BankAccount | None, data: Any, amount: Decimal
) -> dict[str, Any]:
    payable = (
        db.query(Payable)
        .filter(Payable.id == data.targetId, Payable.deletedAt.is_(None))
        .with_for_update(of=Payable)
        .populate_existing()
        .first()
    )
    if payable is None:
        raise TargetNotFound
    if payable.canceledAt is not None or payable.replaced_by_id is not None:
        raise PayableConflict("Esse lançamento está cancelado")
    if account is None or payable.company_id != account.company_id:
        raise PayableConflict("O lançamento é de outra empresa, não da dona da conta bancária")
    if payable_service.paid_amount(payable) <= 0:
        raise PayableConflict("Esse lançamento ainda não tem baixa: dê a baixa antes de conciliar")
    if not any(
        payment.bank_account_id == tx.bank_account_id
        for payment in payable_service._active_payments(payable)
    ):
        # a sugestão e a diferença olham a mesma conta: ligar a outra deixaria a baixa "sem linha"
        raise PayableConflict("A baixa desse lançamento foi em outra conta bancária")
    item_id = None
    if payable.items:
        item = next((i for i in payable.items if i.id == data.itemId), None)
        if data.itemId is None:
            raise PayableInvalid("Escolha a pessoa do lançamento")
        if item is None:
            raise PayableInvalid("Essa pessoa não é deste lançamento")
        if item.id in _linked_item_ids(db, payable.id):
            raise PayableConflict("Essa pessoa já foi conciliada com outra linha")
        if item.amount != amount:
            raise PayableConflict(
                f"O valor da linha ({format_brl(amount)}) não é o da pessoa "
                f"({format_brl(item.amount)})"
            )
        item_id = item.id
    elif data.itemId is not None:
        raise PayableInvalid("Esse lançamento não tem pessoas")
    total = _linked_total(db, payable_id=payable.id) + amount
    ceiling = _payable_ceiling(payable)
    if total > ceiling:
        raise PayableConflict(
            f"As linhas somam {format_brl(total)}, mas o lançamento é de {format_brl(ceiling)}"
        )
    return {"payable_id": payable.id, "payable_item_id": item_id}


def _link_receivable(
    db: Session,
    tx: BankTransaction,
    account: BankAccount | None,
    receivable_id: int,
    amount: Decimal,
) -> dict[str, Any]:
    receivable = (
        db.query(Receivable)
        .filter(Receivable.id == receivable_id, Receivable.deletedAt.is_(None))
        .with_for_update(of=Receivable)
        .populate_existing()
        .first()
    )
    if receivable is None:
        raise TargetNotFound
    if receivable.canceledAt is not None:
        raise PayableConflict("Esse lançamento está cancelado")
    if account is None or receivable.company_id != account.company_id:
        raise PayableConflict("O lançamento é de outra empresa, não da dona da conta bancária")
    if receivable_service.received_amount(receivable) <= 0:
        raise PayableConflict("Esse lançamento ainda não tem baixa: dê a baixa antes de conciliar")
    total = _linked_total(db, receivable_id=receivable.id) + amount
    ceiling = receivable_service.net_amount(receivable)
    if total > ceiling:
        raise PayableConflict(
            f"As linhas somam {format_brl(total)}, mas o lançamento é de {format_brl(ceiling)}"
        )
    return {"receivable_id": receivable.id}


def mark_exception(db: Session, transaction_id: int, data: Any, user: User) -> None:
    """Exceção aceita, com motivo: a linha conta como conciliada, mas sem ligar a lançamento."""
    tx = _transaction(db, transaction_id, lock=True)
    _period_open(db, tx)
    if db.query(BankReconciliation.id).filter_by(bank_transaction_id=tx.id).first():
        raise PayableConflict("Essa linha já foi conciliada")
    reason = (data.reason or "").strip()
    if not reason:
        raise PayableInvalid("Informe o motivo da exceção")
    classification = _classification(data.classification)
    if classification is None:
        raise PayableInvalid("Escolha a classificação da linha")
    db.add(
        BankReconciliation(
            bank_transaction_id=tx.id,
            kind="excecao",
            classification=classification,
            note=reason,
            reconciled_by_id=user.id,
        )
    )
    _event(db, tx, user, f"Marcou {format_brl(abs(tx.amount))} como exceção: {reason}")
    db.commit()


def undo(db: Session, transaction_id: int, reason: str, user: User) -> None:
    """Desfaz a conciliação ou a exceção. Pede motivo, e o histórico guarda quem e por quê."""
    tx = _transaction(db, transaction_id, lock=True)
    _period_open(db, tx)
    current = db.query(BankReconciliation).filter_by(bank_transaction_id=tx.id).first()
    if current is None:
        raise PayableConflict("Essa linha não está conciliada")
    why = (reason or "").strip()
    if not why:
        raise PayableInvalid("Informe o motivo para desfazer")
    what = "a exceção" if current.kind == "excecao" else "a conciliação"
    db.delete(current)
    _event(db, tx, user, f"Desfez {what} de {format_brl(abs(tx.amount))}: {why}")
    db.commit()


def _label(db: Session, row: BankReconciliation) -> str:
    if row.kind == "excecao":
        return f"Exceção: {row.note}"
    if row.payable_id is not None:
        payable = db.get(Payable, row.payable_id)
        text = payable.description if payable else f"Conta a pagar #{row.payable_id}"
        if row.payable_item_id is not None and payable is not None:
            item = next((i for i in payable.items if i.id == row.payable_item_id), None)
            if item is not None:
                text = f"{text} · {item.name}"
        return text
    receivable = db.get(Receivable, row.receivable_id)
    return receivable.description if receivable else f"Conta a receber #{row.receivable_id}"


def attach_reconciliations(db: Session, items: list[dict[str, Any]]) -> None:
    """Põe em cada linha do extrato listada o que foi feito com ela (ou nada, se está pendente)."""
    rows = {
        r.bank_transaction_id: r
        for r in db.query(BankReconciliation).filter(
            BankReconciliation.bank_transaction_id.in_([i["id"] for i in items])
        )
    }
    names = {
        user_id: name
        for user_id, name in db.query(User.id, User.name).filter(
            User.id.in_({r.reconciled_by_id for r in rows.values()})
        )
    }
    for item in items:
        row = rows.get(item["id"])
        if row is None:
            item["reconciliation"] = None
            continue
        item["reconciliation"] = {
            "kind": row.kind,
            "classification": row.classification,
            "classificationLabel": CLASSIFICATIONS.get(row.classification or ""),
            "label": _label(db, row),
            "targetKind": "payable"
            if row.payable_id is not None
            else ("receivable" if row.receivable_id is not None else None),
            "targetId": row.payable_id or row.receivable_id,
            "nfNumber": row.nfNumber,
            "nfIssuedOn": row.nfIssuedOn,
            "by": names.get(row.reconciled_by_id),
            "at": row.createdAt,
        }
