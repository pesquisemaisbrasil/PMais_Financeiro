import csv
import io
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, text
from sqlalchemy.orm import Session, selectinload

from core import company_scope
from core.print_table import build_print
from core.query_lists import as_list
from core.text import (
    csv_cell,
    format_brl,
    format_brl_plain,
    format_date_br,
    launch_date,
    matches_words,
    normalize,
    parse_search_amount,
)
from core.xlsx import build_xlsx
from models.payable import (
    Payable,
    PayableAdjustment,
    PayableAllocation,
    PayableAttachment,
    PayableEvent,
    PayableItem,
    PayablePayment,
)
from models.project_ref import ProjectRef
from models.reference import (
    BankAccount,
    BusinessUnit,
    Company,
    CostCenter,
    Customer,
    ExpenseCategory,
    PaymentMethod,
    Project,
    Supplier,
)
from models.user import User
from schemas.payable import (
    AllocationIn,
    BatchEdit,
    BatchPaymentCreate,
    BatchReclassify,
    PayableCreate,
    PayableUpdate,
    PaymentBatchReverse,
    PaymentCreate,
    PaymentReverse,
    ProvisionReplace,
)
from services import adjustments as adj

# Quantas contas cada página mostra; a pessoa escolhe 12, 50, 100 ou todas (`page_size=0`,
# reunião de 04/12/2026: "eu coloco para mostrar tudo").
PAGE_SIZE = 12
ZERO = Decimal("0")
CENT = Decimal("0.01")
OVERDUE_SITUATIONS = ("vencido", "devolvido")
BADGE_SITUATIONS = ("vencido", "hoje", "devolvido")
CONNECT_PAYMENT_DETAIL = (
    "Lançamento do Connect se paga pelo PDF de comprovantes: abra os itens e envie o PDF"
)
# fase 4: o estorno daqui não desfaria a baixa no Connect, e a entrevista ficaria paga lá
CONNECT_REVERSE_DETAIL = (
    "Essa baixa foi dada no P+ Connect: use Desfazer baixa, que desfaz lá e aqui"
)


class PayableNotFound(Exception):
    pass


class PayableConflict(Exception):
    """Regra de negócio que impede a ação (HTTP 409)."""


class PayableInvalid(Exception):
    """Dado que não fecha (HTTP 422), com a mensagem da regra."""


def today() -> date:
    return launch_date(datetime.now(UTC))


def _period_open(db: Session, company_id: int, day: date) -> None:
    """Recusa data de mês fechado. Import preguiçoso: `period_lock` importa este módulo."""
    from services import period_lock

    period_lock.ensure_open(db, company_id, day)


# ---- Valores e situação: sempre calculados, nunca gravados ----


def reversed_ids(payable: Payable) -> set[int]:
    return {p.reverses_id for p in payable.payments if p.reverses_id is not None}


def _active_payments(payable: Payable) -> list[PayablePayment]:
    undone = reversed_ids(payable)
    return [p for p in payable.payments if p.kind == "pagamento" and p.id not in undone]


def paid_amount(payable: Payable) -> Decimal:
    return sum((p.amount for p in _active_payments(payable)), ZERO)


def net_amount(payable: Payable) -> Decimal:
    """O que de fato se paga: o valor com os acréscimos, menos descontos e impostos da conta."""
    return adj.net(payable.amount, payable.adjustments)


def pending_amount(payable: Payable) -> Decimal:
    """Pendente = líquido + juros e multa das baixas - desconto das baixas - baixas."""
    if payable.canceledAt is not None or payable.replaced_by_id is not None:
        return ZERO
    active = _active_payments(payable)
    surcharge = sum((p.surcharge for p in active), ZERO)
    discount = sum((p.discount for p in active), ZERO)
    return net_amount(payable) + surcharge - discount - paid_amount(payable)


def _returned(payable: Payable) -> bool:
    """Houve Pix devolvido, e nenhuma baixa válida depois dele."""
    returned = [p.id for p in payable.payments if p.kind == "devolucao"]
    last_active = max((p.id for p in _active_payments(payable)), default=0)
    return bool(returned) and max(returned) > last_active


def situation(payable: Payable, on: date) -> str:
    if payable.canceledAt is not None:
        return "cancelado"
    if payable.replaced_by_id is not None:
        return "substituido"
    if pending_amount(payable) <= 0:
        return "pago"
    if _returned(payable):
        return "devolvido"
    if payable.dueDate < on:
        return "vencido"
    if payable.dueDate == on:
        return "hoje"
    return "parcial" if paid_amount(payable) > 0 else "a_vencer"


def docs_late(payable: Payable) -> bool:
    """Documentação que chegou com menos de 3 dias do vencimento."""
    received = payable.docsReceivedOn
    return received is not None and (payable.dueDate - received).days < 3


def payee_name(payable: Payable) -> str:
    return payable.payeeName or (payable.supplier.name if payable.supplier else "—")


def can_pay_directly(payable: Payable) -> bool:
    return (
        pending_amount(payable) > 0
        and payable.type == "real"
        and payable.origin != "connect"
        and not payable.paidByReceipts
        and payable.canceledAt is None
    )


REPLACED_DETAIL = "Essa provisão já foi substituída — ela fica só no histórico"
RECEIPTS_DETAIL = (
    "Este lançamento de incentivos é baixado pelos comprovantes Pix: use Baixar pelos comprovantes"
)
PROJECT_REQUIRED = "Escolha o projeto. Toda conta tem projeto, até a administrativa"
CLOSED_PROJECT = "Projeto fechado — peça a reabertura a um administrador"


def inactive_project(project: Project) -> str:
    """Projeto inativo (18/11) não recebe lançamento novo; o que já está nele continua."""
    return f"Projeto PRJ-{project.code} está inativo: reative em Cadastros para lançar nele"


def can_replace(payable: Payable) -> bool:
    return (
        payable.type == "provisao" and payable.canceledAt is None and payable.replaced_by_id is None
    )


# ---- Lista ----

Predicate = Callable[[Payable, date], bool]

INDICATORS: dict[str, Predicate] = {
    "total": lambda p, on: p.canceledAt is None and p.replaced_by_id is None,
    "pagos": lambda p, on: situation(p, on) == "pago",
    "pendentes": lambda p, on: pending_amount(p) > 0 and p.type == "real",
    "vencidos": lambda p, on: situation(p, on) in OVERDUE_SITUATIONS,
    "hoje": lambda p, on: situation(p, on) == "hoje",
    "avencer": lambda p, on: situation(p, on) in ("a_vencer", "parcial") and p.type == "real",
    "provisoes": lambda p, on: (
        p.type == "provisao" and p.canceledAt is None and p.replaced_by_id is None
    ),
    "cancelados": lambda p, on: p.canceledAt is not None,
}

TABS: dict[str, Callable[[Payable, dict[int, int]], bool]] = {
    "todas": lambda p, counts: True,
    "agrupados": lambda p, counts: counts.get(p.id, 0) > 0 and p.origin != "connect",
    "provisoes": lambda p, counts: p.type == "provisao",
    "connect": lambda p, counts: p.origin == "connect",
    "relatorio": lambda p, counts: p.origin == "relatorio",
}


def _indicator_predicate(indicator: str, filters: dict[str, Any]) -> Predicate:
    """Quem escolhe "Cancelada" ou "Substituída" em Situação quer ver essas contas, e o card de
    Total as tira: nesse caso a escolha manda e o indicador não filtra."""
    if {"cancelado", "substituido"} & set(as_list(filters.get("situation"))):
        return lambda p, on: True
    return INDICATORS[indicator]


def allocation_shares(total: Decimal, payable: Payable) -> dict[int, Decimal]:
    """Reparte `total` (líquido, pago ou pendente da conta) entre os projetos, pela parte de cada
    um no valor da conta. A diferença de centavos fica com o último: a soma dos projetos dá o
    total da conta. O relatório do projeto e a lista filtrada por projeto usam a mesma conta."""
    allocations = sorted(payable.allocations, key=lambda a: a.id)
    shares: dict[int, Decimal] = {}
    given = ZERO
    for index, allocation in enumerate(allocations):
        if index == len(allocations) - 1:
            share = total - given
        else:
            share = (total * allocation.amount / payable.amount).quantize(CENT)
        shares[allocation.project_id] = shares.get(allocation.project_id, ZERO) + share
        given += share
    return shares


# Focus: os projetos de uma conta com rateio que a lista está olhando. Sem focus, vale a conta
# inteira.
Focus = dict[int, frozenset[int]]


def searched_project_code(search: str | None) -> str | None:
    """A busca que é só o número de um projeto ("1771" ou "PRJ-1771"), em minúsculas."""
    words = (search or "").strip().casefold().removeprefix("prj").lstrip("- ").split()
    return words[0] if len(words) == 1 else None


def _focus(payables: list[Payable], filters: dict[str, Any], search: str | None) -> Focus:
    """Reunião de 04/12/2026: a conta com rateio é um pagamento só, mas quem procura um projeto
    (pelo filtro Projeto ou pela busca com o número dele) vê só a parte desse projeto. Contas
    lançadas separadas nunca se juntam: isto vale só para as partes de uma mesma conta."""
    chosen = set(as_list(filters.get("project")))
    code = None if chosen else searched_project_code(search)
    if not chosen and not code:
        return {}
    focus: Focus = {}
    for payable in payables:
        projects = {a.project_id for a in payable.allocations}
        if len(projects) < 2:
            continue
        seen = (
            projects & chosen
            if chosen
            else {a.project_id for a in payable.allocations if a.project.code.casefold() == code}
        )
        if seen and seen != projects:
            focus[payable.id] = frozenset(seen)
    return focus


def project_part(total: Decimal, payable: Payable, projects: frozenset[int] | None) -> Decimal:
    """A parte dos projetos procurados em `total`; sem focus, o total da conta."""
    if projects is None:
        return total
    shares = allocation_shares(total, payable)
    return sum((shares.get(project_id, ZERO) for project_id in projects), ZERO)


def part_amounts(
    payable: Payable, projects: frozenset[int] | None
) -> tuple[Decimal, Decimal, Decimal]:
    """O líquido, o pago e o pendente dos projetos procurados na conta (sem focus, da conta
    inteira). O pendente da parte é a conta do pendente feita com as partes (líquido + juros e
    multa - desconto das baixas - pago): pago + pendente fecha o valor na linha, e a soma dos
    projetos continua dando o pendente da conta. A lista, a exportação e o relatório do projeto
    usam esta conta."""
    net, paid, pending = net_amount(payable), paid_amount(payable), pending_amount(payable)
    if projects is None:
        return net, paid, pending
    net_part = project_part(net, payable, projects)
    paid_part = project_part(paid, payable, projects)
    if payable.canceledAt is not None or payable.replaced_by_id is not None:
        return net_part, paid_part, ZERO
    # o que as baixas somaram ou tiraram além do valor: juros e multa - desconto
    settled = project_part(pending - net + paid, payable, projects)
    return net_part, paid_part, net_part + settled - paid_part


# qual dos três valores de `part_amounts`
NET, PAID, PENDING = 0, 1, 2


def _indicator_value(key: str, payables: list[Payable], focus: Focus) -> Decimal:
    if key == "pagos":
        which = PAID
    elif key in ("total", "provisoes", "cancelados"):
        which = NET
    else:
        which = PENDING
    return sum((part_amounts(p, focus.get(p.id))[which] for p in payables), ZERO)


def period_range(mode: str, ref: date) -> tuple[date | None, date | None]:
    if mode == "dia":
        return ref, ref
    if mode == "semana":
        start = ref - timedelta(days=ref.weekday())
        return start, start + timedelta(days=6)
    if mode == "mes":
        start = ref.replace(day=1)
        return start, (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    if mode == "ano":
        return ref.replace(month=1, day=1), ref.replace(month=12, day=31)
    return None, None


def _base_query(db: Session) -> Any:
    return (
        db.query(Payable)
        .filter(Payable.deletedAt.is_(None))
        # Ordem fixa: títulos com o mesmo vencimento não trocam de página entre duas leituras.
        .order_by(Payable.id)
        .options(
            selectinload(Payable.supplier),
            selectinload(Payable.category),
            selectinload(Payable.cost_center),
            selectinload(Payable.payment_method),
            selectinload(Payable.company),
            selectinload(Payable.allocations).selectinload(PayableAllocation.project),
            selectinload(Payable.payments),
            selectinload(Payable.adjustments),
            selectinload(Payable.replaced_provisions),
        )
    )


def _item_counts(db: Session, ids: Iterable[int]) -> dict[int, int]:
    rows = (
        db.query(PayableItem.payable_id, func.count(PayableItem.id))
        .filter(PayableItem.payable_id.in_(list(ids)))
        .group_by(PayableItem.payable_id)
        .all()
    )
    return {payable_id: count for payable_id, count in rows}


def _attachment_counts(db: Session, ids: Iterable[int]) -> dict[int, int]:
    """Documentos que ainda estão na conta (o tirado sai da conta e não conta)."""
    rows = (
        db.query(PayableAttachment.payable_id, func.count(PayableAttachment.id))
        .filter(
            PayableAttachment.payable_id.in_(list(ids)),
            PayableAttachment.deletedAt.is_(None),
        )
        .group_by(PayableAttachment.payable_id)
        .all()
    )
    return {payable_id: count for payable_id, count in rows}


def _sort_key(column: str, on: date, focus: Focus | None = None) -> Callable[[Payable], Any]:
    parts = focus or {}

    def part(which: int) -> Callable[[Payable], Decimal]:
        return lambda p: part_amounts(p, parts.get(p.id))[which]

    def first_project(p: Payable) -> tuple[int, int, str]:
        # o primeiro projeto mostrado na linha (na lista procurada por projeto, o procurado), na
        # ordem dos códigos (999 antes de 1804); sem projeto, no fim
        projects = parts.get(p.id)
        shown = [a for a in p.allocations if projects is None or a.project_id in projects]
        if not shown:
            return (1, 0, "")
        return (0, len(shown[0].project.code), shown[0].project.code)

    keys: dict[str, Callable[[Payable], Any]] = {
        "vencimento": lambda p: p.dueDate,
        "fornecedor": lambda p: payee_name(p).casefold(),
        "documento": lambda p: (p.documentNumber or "").casefold(),
        "projeto": first_project,
        "categoria": lambda p: p.category.name.casefold(),
        "centro": lambda p: p.cost_center.path.casefold(),
        "forma": lambda p: p.payment_method.name.casefold(),
        "empresa": lambda p: p.company.label.casefold(),
        "situacao": lambda p: situation(p, on),
        "valor": part(NET),
        "pago": part(PAID),
        "pendente": part(PENDING),
    }
    return keys[column]


def sheet_outdated(payable: Payable) -> bool:
    """A conta Do Connect mudou depois da planilha baixada (services/sheet_marks.py) e ainda tem
    alguém a pagar: paga ou cancelada, não há planilha nova a baixar, e a marca sai da tela."""
    return (
        payable.sheetStaleAt is not None
        and payable.sheetGeneratedAt is not None
        and payable.canceledAt is None
        and pending_amount(payable) > 0
    )


def _project_part_out(payable: Payable, projects: frozenset[int] | None) -> dict[str, Any] | None:
    """Na lista procurada por projeto, a parte dele na conta com rateio (reunião de 04/12)."""
    if projects is None:
        return None
    amount, paid, pending = part_amounts(payable, projects)
    return {"projectIds": sorted(projects), "amount": amount, "paid": paid, "pending": pending}


def _allocations_out(payable: Payable) -> list[dict[str, Any]]:
    """Os projetos da conta, com o valor de cada um no rateio (principal) e a parte dele no
    líquido, a que a lista e o relatório do projeto mostram."""
    shares = allocation_shares(net_amount(payable), payable)
    return [
        {
            "projectId": a.project_id,
            "code": a.project.code,
            "amount": a.amount,
            "share": shares.get(a.project_id, ZERO),
        }
        for a in payable.allocations
    ]


def row(
    payable: Payable,
    on: date,
    item_count: int,
    attachment_count: int = 0,
    projects: frozenset[int] | None = None,
) -> dict[str, Any]:
    return {
        "id": payable.id,
        "type": payable.type,
        "origin": payable.origin,
        "situation": situation(payable, on),
        "dueDate": payable.dueDate,
        "payee": payee_name(payable),
        "description": payable.description,
        "documentType": payable.documentType,
        "documentNumber": payable.documentNumber,
        "allocations": _allocations_out(payable),
        "categoryName": payable.category.name,
        "costCenterName": payable.cost_center.path,
        "paymentMethodName": payable.payment_method.name,
        "companyName": payable.company.label,
        "amount": net_amount(payable),
        "grossAmount": payable.amount,
        "paid": paid_amount(payable),
        "pending": pending_amount(payable),
        "projectPart": _project_part_out(payable, projects),
        "docsLate": docs_late(payable),
        "barcode": payable.barcode,
        "itemCount": item_count,
        "attachmentCount": attachment_count,
        "supplierId": payable.supplier_id,
        "payOn": payable.payOn,
        "competence": payable.competence,
        "notes": payable.notes,
        "canPayDirectly": can_pay_directly(payable),
        "paidByReceipts": payable.paidByReceipts,
        "canReplace": can_replace(payable),
        # conta Do Connect (fase 3): a planilha já baixada (a tela avisa antes de outra) e a conta
        # que mudou depois dela
        "sheetGeneratedAt": payable.sheetGeneratedAt,
        "sheetOutdated": sheet_outdated(payable),
        "replaces": (
            payable.replaced_provisions[0].amount if payable.replaced_provisions else None
        ),
        "series": (
            {
                "id": payable.series.id,
                "index": payable.seriesIndex,
                "count": payable.series.count,
                "kind": payable.series.kind,
                "estimated": payable.series.estimated,
            }
            if payable.series
            else None
        ),
    }


def _search_text(payable: Payable) -> str:
    """Tudo em que a busca procura, já sem acento e sem diferença de maiúscula."""
    parts = [
        payable.description,
        payable.payeeName,
        payable.documentNumber,
        payable.supplier.name if payable.supplier else None,
        payable.supplier.nickname if payable.supplier else None,
        payable.category.name,
        *(f"PRJ-{a.project.code} {a.project.title}" for a in payable.allocations),
    ]
    return normalize(" ".join(part for part in parts if part))


def matches_search(payable: Payable, search: str) -> bool:
    """Cada palavra precisa aparecer, em qualquer ordem e em qualquer pedaço ("pro" acha
    "provisão" e "professor"; "grafica" acha "Gráfica"). Um valor ("588,22", "R$ 1.200") acha a
    conta com esse valor, líquido ou principal (testes de 16/11, A10 e A11)."""
    amount = parse_search_amount(search)
    if amount is not None and amount in (payable.amount, net_amount(payable)):
        return True
    return matches_words(_search_text(payable), search)


def _filtered(
    db: Session,
    *,
    mode: str,
    ref: date | None,
    custom_range: tuple[date, date] | None,
    date_field: str,
    filters: dict[str, Any],
    search: str | None,
) -> tuple[date, date | None, date | None, list[Payable]]:
    on = today()
    start, end = custom_range or period_range(mode, ref or on)
    query = _base_query(db)
    if start and end:
        if date_field == "baixa":
            undone = db.query(PayablePayment.reverses_id).filter(
                PayablePayment.reverses_id.isnot(None)
            )
            query = query.filter(
                Payable.payments.any(
                    and_(
                        PayablePayment.kind == "pagamento",
                        PayablePayment.paidOn >= start,
                        PayablePayment.paidOn <= end,
                        PayablePayment.id.notin_(undone),
                    )
                )
            )
        elif date_field == "competencia":
            query = query.filter(
                Payable.competence >= start.strftime("%Y-%m"),
                Payable.competence <= end.strftime("%Y-%m"),
            )
        else:
            query = query.filter(Payable.dueDate >= start, Payable.dueDate <= end)
    columns = {
        "supplier": Payable.supplier_id,
        "category": Payable.category_id,
        "company": Payable.company_id,
        "unit": Payable.unit_id,
        "costCenter": Payable.cost_center_id,
        "paymentMethod": Payable.payment_method_id,
        "kind": Payable.type,
    }
    # Cada filtro aceita mais de uma opção: dentro do filtro vale "ou", entre filtros vale "e".
    for key, column in columns.items():
        chosen = as_list(filters.get(key))
        if chosen:
            query = query.filter(column.in_(chosen))
    projects = as_list(filters.get("project"))
    if projects:
        query = query.filter(Payable.allocations.any(PayableAllocation.project_id.in_(projects)))
    # shortcut: situação e busca calculadas em Python, com tudo do período em memória; mover para
    # SQL quando um período passar de dezenas de milhares de títulos.
    payables: list[Payable] = query.all()
    if (search or "").strip():
        payables = [p for p in payables if matches_search(p, search or "")]
    wanted = as_list(filters.get("situation"))
    if wanted:
        payables = [p for p in payables if situation(p, on) in wanted]
    return on, start, end, payables


def list_payables(
    db: Session,
    *,
    mode: str,
    ref: date | None,
    custom_range: tuple[date, date] | None = None,
    date_field: str = "vencimento",
    indicator: str,
    tab: str,
    filters: dict[str, Any],
    search: str | None,
    sort: str,
    descending: bool,
    page: int,
    page_size: int = PAGE_SIZE,
) -> dict[str, Any]:
    """`page_size=0` mostra todas as contas numa página só."""
    on, start, end, payables = _filtered(
        db,
        mode=mode,
        ref=ref,
        custom_range=custom_range,
        date_field=date_field,
        filters=filters,
        search=search,
    )
    counts = _item_counts(db, [p.id for p in payables])
    focus = _focus(payables, filters, search)

    wanted = _indicator_predicate(indicator, filters)
    by_tab = [p for p in payables if TABS[tab](p, counts)]
    by_indicator = [p for p in payables if wanted(p, on)]
    selected = [p for p in by_tab if wanted(p, on)]
    selected.sort(key=_sort_key(sort, on, focus), reverse=descending)

    indicators = {}
    for key, predicate in INDICATORS.items():
        matching = [p for p in by_tab if predicate(p, on)]
        indicators[key] = {"value": _indicator_value(key, matching, focus), "count": len(matching)}

    size = page_size or max(len(selected), 1)
    first = (page - 1) * size
    shown = selected[first : first + size]
    documents = _attachment_counts(db, [p.id for p in shown])

    def total(which: int) -> Decimal:
        return sum((part_amounts(p, focus.get(p.id))[which] for p in selected), ZERO)

    return {
        "today": on,
        "rangeStart": start,
        "rangeEnd": end,
        "items": [
            row(p, on, counts.get(p.id, 0), documents.get(p.id, 0), focus.get(p.id)) for p in shown
        ],
        "total": len(selected),
        "page": page,
        "pageSize": size,
        "filteredAmount": total(NET),
        "filteredPaid": total(PAID),
        "filteredPending": total(PENDING),
        "indicators": indicators,
        "tabs": {
            key: sum(1 for p in by_indicator if predicate(p, counts))
            for key, predicate in TABS.items()
        },
    }


SITUATION_LABELS = {
    "pago": "Paga",
    "parcial": "Parcial",
    "vencido": "Vencida",
    "hoje": "Vence hoje",
    "a_vencer": "A vencer",
    "devolvido": "Devolvida",
    "cancelado": "Cancelada",
    "substituido": "Substituída",
}
INDICATOR_LABELS = {
    "total": "Total",
    "pagos": "Pagos",
    "pendentes": "Pendentes",
    "vencidos": "Vencidos",
    "hoje": "Hoje",
    "avencer": "A vencer",
    "provisoes": "Provisões",
    "cancelados": "Canceladas",
}
DATE_FIELD_LABELS = {"vencimento": "vencimento", "competencia": "competência", "baixa": "baixa"}


def _filter_names(db: Session, filters: dict[str, Any]) -> list[str]:
    named: list[tuple[str, type[Any], str]] = [
        ("supplier", Supplier, "fornecedor"),
        ("project", Project, "projeto"),
        ("category", ExpenseCategory, "categoria"),
        ("company", Company, "empresa"),
        ("unit", BusinessUnit, "unidade"),
        ("costCenter", CostCenter, "centro de custo"),
        ("paymentMethod", PaymentMethod, "forma"),
    ]
    names = []
    for key, model, label in named:
        chosen = as_list(filters.get(key))
        if chosen:
            shown: list[str] = []
            for record_id in chosen:
                record = db.get(model, record_id)
                shown.append(str(getattr(record, "name", None) or getattr(record, "code", "—")))
            names.append(f"{label}={' ou '.join(shown)}")
    if filters.get("situation"):
        shown_situations = [SITUATION_LABELS[s] for s in as_list(filters["situation"])]
        names.append(f"situação={' ou '.join(shown_situations)}")
    if filters.get("kind"):
        names.append(f"tipo={' ou '.join(as_list(filters['kind']))}")
    return names


def _export_amounts(payable: Payable, projects: frozenset[int] | None) -> list[Decimal]:
    """Principal, acréscimos, descontos, impostos, líquido, pago e pendente da linha exportada.
    Na parte de um projeto, o líquido, o pago e o pendente são os da lista (`part_amounts`), e o
    principal sai deles: principal + acréscimos - descontos - impostos fecha o líquido na linha,
    e a soma dos projetos continua dando o principal da conta."""
    additions = adj.total(payable.adjustments, "acrescimo")
    discounts = adj.total(payable.adjustments, "desconto")
    taxes = adj.total(payable.adjustments, "imposto")
    net, paid, pending = part_amounts(payable, projects)
    if projects is None:
        return [payable.amount, additions, discounts, taxes, net, paid, pending]
    additions = project_part(additions, payable, projects)
    discounts = project_part(discounts, payable, projects)
    taxes = project_part(taxes, payable, projects)
    return [net - additions + discounts + taxes, additions, discounts, taxes, net, paid, pending]


def _export_table(
    db: Session,
    *,
    mode: str,
    ref: date | None,
    custom_range: tuple[date, date] | None = None,
    date_field: str = "vencimento",
    indicator: str,
    tab: str,
    filters: dict[str, Any],
    search: str | None,
    sort: str,
    descending: bool,
) -> tuple[str, list[str], list[list[Any]]]:
    """O que as exportações levam: título com os filtros, cabeçalhos e uma linha por conta, com
    data, dinheiro e texto nos tipos de verdade (cada formato decide como escrever)."""
    on, start, end, payables = _filtered(
        db,
        mode=mode,
        ref=ref,
        custom_range=custom_range,
        date_field=date_field,
        filters=filters,
        search=search,
    )
    counts = _item_counts(db, [p.id for p in payables])
    focus = _focus(payables, filters, search)
    wanted = _indicator_predicate(indicator, filters)
    selected = [p for p in payables if TABS[tab](p, counts) and wanted(p, on)]
    selected.sort(key=_sort_key(sort, on, focus), reverse=descending)

    period = (
        f"{format_date_br(start)} a {format_date_br(end)}" if start and end else "todo o período"
    )
    header = [
        f"Contas a pagar · {period} por {DATE_FIELD_LABELS[date_field]}",
        INDICATOR_LABELS[indicator],
        "filtros: " + (", ".join(_filter_names(db, filters)) or "nenhum"),
    ]
    if (search or "").strip():
        header.append(f"busca: {search}")
    if any(p.id in focus for p in selected):
        header.append("conta com rateio: só a parte do projeto procurado")

    headers = [
        "Vencimento",
        "Fornecedor",
        "Descrição",
        "Documento",
        "Projeto",
        "Plano de contas",
        "Centro de custo",
        "Forma",
        "Empresa",
        "Situação",
        "Valor principal",
        "Acréscimos",
        "Descontos",
        "Impostos",
        "Valor líquido",
        "Pago",
        "Pendente",
        "Nº da conta",  # no fim: as colunas de cima não mudam de posição (impressão e totais)
    ]
    rows: list[list[Any]] = []
    for p in selected:
        # só o número, como na lista: o do sistema antigo já vem como "NF 68" (Bruno, 27/11/2026)
        document = p.documentNumber or ""
        projects = focus.get(p.id)
        shown = [a for a in p.allocations if projects is None or a.project_id in projects]
        project_text = " ".join(f"PRJ-{a.project.code}" for a in shown)
        if projects is not None:
            project_text += f" (rateio entre {len({a.project_id for a in p.allocations})} projetos)"
        rows.append(
            [
                p.dueDate,
                payee_name(p),
                p.description,
                document,
                project_text,
                p.category.name,
                p.cost_center.path,
                p.payment_method.name,
                p.company.label,
                SITUATION_LABELS[situation(p, on)],
                *_export_amounts(p, projects),
                p.id,
            ]
        )
    return " · ".join(header), headers, rows


EXPORT_MONEY_COLUMNS = (10, 11, 12, 13, 14, 15, 16)


def _csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, date):
        return format_date_br(value)
    if isinstance(value, Decimal):
        return format_brl_plain(value)
    if isinstance(value, int):
        return value
    return csv_cell(str(value))


# Vencimento, Fornecedor, Descrição, Documento, Projeto, Situação, Valor líquido, Pago e Pendente
PRINT_COLUMNS = (0, 1, 2, 3, 4, 9, 14, 15, 16)
PRINT_MONEY = (14, 15, 16)


def print_table(db: Session, **query: Any) -> dict[str, Any]:
    """Tudo o que os filtros trazem, sem paginar, nas colunas que cabem numa folha."""
    title, headers, rows = _export_table(db, **query)
    return build_print(title, headers, rows, PRINT_COLUMNS, PRINT_MONEY)


def export_csv(db: Session, **query: Any) -> str:
    """Tudo o que os filtros trazem, sem paginar, com os filtros na primeira linha."""
    title, headers, rows = _export_table(db, **query)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
    writer.writerow([csv_cell(title)])
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_csv_value(value) for value in row])
    # BOM: o Excel só lê os acentos com ele.
    return "\ufeff" + output.getvalue()


def export_xlsx(db: Session, **query: Any) -> bytes:
    """O mesmo da exportação em CSV, em .xlsx, com os totais no fim."""
    title, headers, rows = _export_table(db, **query)
    return build_xlsx(
        sheet="Contas a pagar",
        title=title,
        headers=headers,
        rows=rows,
        total_columns=EXPORT_MONEY_COLUMNS,
    )


ITEM_EXPORT_HEADERS = [
    "Pessoa",
    "Chave Pix (mascarada)",
    "Data da pesquisa",
    "Nota",
    "Valor",
    "Situação",
]


def _item_note(item: PayableItem) -> str:
    """A coluna Nota: "Sem nota" para incentivo e Sem NF; NF com o número; RPA como está."""
    if item.documentType in ("Incentivo", "Sem NF"):
        return "Sem nota"
    if item.documentType == "NF":
        return f"NF {item.invoiceNumber}" if item.invoiceNumber else "NF"
    return str(item.documentType)


def item_paid_on(payable: Payable, item: PayableItem) -> date | None:
    """O dia em que a pessoa foi paga: o do comprovante dela, ou o da última baixa quando o
    lançamento inteiro já foi pago. Com baixa parcial, não dá para saber quem recebeu."""
    if payable.canceledAt is not None:
        return None
    own = own_paid_on(payable, item)
    if own:
        return own
    # baixa pessoa por pessoa (comprovantes, 27/11): quem não tem a sua não foi paga
    if any(p.item_id is not None for p in payable.payments):
        return None
    if paid_amount(payable) == 0 or pending_amount(payable) > 0:
        return None
    return max((p.paidOn for p in _active_payments(payable)), default=None)


def own_paid_on(payable: Payable, item: PayableItem) -> date | None:
    """O dia do pagamento da própria pessoa: o do comprovante (Connect) ou o do Pix dela na baixa
    pelos comprovantes. Pix estornado não conta."""
    if item.paidOn:
        return item.paidOn
    days = [p.paidOn for p in _active_payments(payable) if p.item_id == item.id]
    return max(days, default=None)


def _item_status(payable: Payable, item: PayableItem) -> str:
    """Como a pessoa está de pagamento (o mesmo texto da tela): vale o do lançamento inteiro, e a
    pessoa paga pelo comprovante sabe o próprio dia."""
    if payable.canceledAt is not None:
        return "Cancelada"
    paid_on = item_paid_on(payable, item)
    if paid_on:
        return f"Paga em {format_date_br(paid_on)}"
    # na baixa pessoa por pessoa (comprovantes), quem não tem o seu Pix está a pagar
    if paid_amount(payable) == 0 or any(p.item_id is not None for p in payable.payments):
        return "A pagar"
    if pending_amount(payable) > 0:
        return "Baixa parcial do lançamento"
    return "Paga"


def export_items_xlsx(db: Session, payable_id: int, user: User) -> tuple[bytes, str]:
    """As pessoas do lançamento em Excel, com a chave Pix mascarada (a completa não é guardada).
    Vale para todo lançamento com pessoas (incentivo, folha); cada download fica no histórico."""
    payable = _get(db, payable_id)
    people = sorted(payable.items, key=lambda item: item.id)
    if not people:
        raise PayableInvalid("Esse lançamento não tem pessoas")
    # na folha do Connect a pessoa pode ter duas linhas (entrevistas e adiantamento)
    count = len({item.connect_interviewer_id or -item.id for item in people})
    projects = ", ".join(f"PRJ-{a.project.code}" for a in payable.allocations) or "sem projeto"
    title = (
        f"{payable.description} · {projects} · vence {format_date_br(payable.dueDate)} · "
        f"{count} {'pessoa' if count == 1 else 'pessoas'}"
    )
    rows = [
        [
            item.name,
            item.pix_masked or "",
            item.surveyDate,
            _item_note(item),
            item.amount,
            _item_status(payable, item),
        ]
        for item in people
    ]
    audit(db, payable, user, f"Documento baixado: planilha das pessoas ({count} pessoas)")
    db.commit()
    code = payable.allocations[0].project.code if len(payable.allocations) == 1 else None
    kind = "incentivos" if payable.origin == "incentivo" else "pessoas"
    name = (
        f"{kind}-PRJ-{code}-{payable.dueDate:%Y-%m-%d}.xlsx"
        if code
        else f"{kind}-{payable.id}.xlsx"
    )
    content = build_xlsx(
        sheet="Pessoas", title=title, headers=ITEM_EXPORT_HEADERS, rows=rows, total_columns=(4,)
    )
    return content, name


def _get(db: Session, payable_id: int, lock: bool = False) -> Payable:
    query = db.query(Payable).filter(Payable.id == payable_id, Payable.deletedAt.is_(None))
    if lock:
        # Dois pedidos ao mesmo tempo não podem pagar o mesmo saldo duas vezes. `of=`: o Postgres
        # não trava o lado opcional do LEFT JOIN da série, então a trava é só da conta.
        query = query.with_for_update(of=Payable)
    payable = query.first()
    if payable is None:
        raise PayableNotFound
    return payable


def detail(db: Session, payable_id: int) -> dict[str, Any]:
    # import preguiçoso: services/reversals importa este módulo
    from services import reversals

    payable = _get(db, payable_id)
    undone = reversed_ids(payable)
    # a baixa feita por comprovante na conta Do Connect: o estado dela no Connect (fase 4)
    connect = reversals.payment_states(db, payable)
    creator = payable.created_by.name if payable.created_by else None
    if creator is None and payable.origin == "connect":
        creator = SYSTEM_NAME
    # Baixar um documento não muda a conta: fica só no histórico.
    changes = [e for e in payable.events if not e.text.startswith("Documento baixado")]
    last = changes[-1] if changes else None
    names = {item.id: item.name for item in payable.items}
    return {
        **row(
            payable,
            today(),
            len(payable.items),
            sum(1 for a in payable.attachments if a.deletedAt is None),
        ),
        "unitId": payable.unit_id,
        "company_id": payable.company_id,
        "supplierId": payable.supplier_id,
        "categoryId": payable.category_id,
        "costCenterId": payable.cost_center_id,
        "paymentMethodId": payable.payment_method_id,
        "unitName": payable.unit.name,
        "issueDate": payable.issueDate,
        "competence": payable.competence,
        "documentDate": payable.documentDate,
        "docsReceivedOn": payable.docsReceivedOn,
        "payOn": payable.payOn,
        "isTransfer": payable.isTransfer,
        "notes": payable.notes,
        "createdAt": payable.createdAt,
        "createdBy": creator,
        "updatedAt": last.createdAt if last else payable.updatedAt,
        "updatedBy": _who(last) if last else creator,
        "items": [
            {
                "id": i.id,
                "name": i.name,
                "documentType": i.documentType,
                "amount": i.amount,
                "invoiceNumber": i.invoiceNumber,
                "invoiceStatus": i.invoiceStatus,
                "invoiceDate": i.invoiceDate,
                "grossAmount": i.grossAmount,
                "surveyDate": i.surveyDate,
                "paidOn": own_paid_on(payable, i),
                "pixMasked": i.pix_masked,
            }
            for i in payable.items
        ],
        "payments": [
            {
                "id": p.id,
                "kind": p.kind,
                "reversesId": p.reverses_id,
                "reversed": p.id in undone,
                "paidOn": p.paidOn,
                "amount": p.amount,
                "surcharge": p.surcharge,
                "discount": p.discount,
                "bankAccountName": p.bank_account.label,
                "paymentMethodName": p.payment_method.name,
                "transactionId": p.transactionId,
                "note": p.note,
                "itemName": names.get(p.item_id),
                "createdByName": p.created_by.name,
                "createdAt": p.createdAt,
                **connect.get(p.id, {}),
            }
            for p in payable.payments
        ],
        "events": [
            {"userName": _who(e), "text": e.text, "createdAt": e.createdAt}
            for e in reversed(payable.events)
        ],
        "adjustments": [
            {"id": a.id, "kind": a.kind, "description": a.description, "amount": a.amount}
            for a in payable.adjustments
        ],
        "attachments": [
            {
                "id": a.id,
                "name": a.name,
                "kind": a.kind,
                "size": a.size,
                "contentType": a.contentType,
                "uploadedBy": a.uploaded_by.name,
                "createdAt": a.createdAt,
                "itemId": a.item_id,
            }
            for a in payable.attachments
            if a.deletedAt is None
        ],
    }


# ---- Escrita ----


# quem aparece no histórico do que o sistema fez sozinho (services/connect_payroll.py)
SYSTEM_NAME = "P+ Connect"


def _who(event: PayableEvent) -> str:
    return str(event.user.name) if event.user else SYSTEM_NAME


def audit(db: Session, payable: Payable, user: User, text: str) -> None:
    db.add(PayableEvent(payable_id=payable.id, user_id=user.id, text=text[:500]))


def _active(db: Session, model: type[Any], record_id: int, label: str) -> Any:
    record = db.get(model, record_id)
    if record is None or not record.active:
        raise PayableInvalid(f"{label} não encontrado ou inativo")
    return record


def _check_allocations(
    db: Session,
    allocations: list[AllocationIn],
    amount: Decimal,
    kept: frozenset[int] = frozenset(),
) -> None:
    """`kept`: projetos que a conta já tinha. Continuam valendo mesmo se o projeto foi inativado."""
    if not allocations:
        return
    total = sum((a.amount for a in allocations), ZERO)
    if total != amount:
        raise PayableInvalid(
            f"As partes do rateio somam {format_brl(total)}, "
            f"mas o lançamento é de {format_brl(amount)}"
        )
    ids = [a.projectId for a in allocations]
    if len(set(ids)) != len(ids):
        raise PayableInvalid("O mesmo projeto aparece mais de uma vez no rateio")
    for allocation in allocations:
        project = db.get(Project, allocation.projectId)
        if project is None or not company_scope.sees_project(db, project):
            raise PayableInvalid(f"Projeto {allocation.projectId} não encontrado")
        if project.status == "encerrado":
            raise PayableConflict("Projeto fechado — peça a reabertura a um administrador")
        if not project.active and project.id not in kept:
            raise PayableConflict(inactive_project(project))


def check_classification(
    db: Session,
    *,
    categoryId: int,
    companyId: int,
    unitId: int,
    costCenterId: int,
    paymentMethodId: int,
) -> None:
    category = _active(db, ExpenseCategory, categoryId, "Plano de contas")
    if category.kind != "despesa":
        raise PayableInvalid("Contas a pagar usam conta de despesa")
    _active(db, Company, companyId, "Empresa")
    _active(db, CostCenter, costCenterId, "Centro de custo")
    _active(db, PaymentMethod, paymentMethodId, "Forma de pagamento")
    unit = _active(db, BusinessUnit, unitId, "Unidade")
    if unit.company_id != companyId:
        raise PayableInvalid("A unidade não é dessa empresa")


def create(db: Session, data: PayableCreate, user: User) -> Payable:
    payable = new_payable(db, data, user)
    db.commit()
    return payable


def new_payable(db: Session, data: PayableCreate, user: User) -> Payable:
    """Valida e grava o título na transação aberta, sem commit: quem chama decide quando fechar."""
    if data.supplierId is not None:
        _active(db, Supplier, data.supplierId, "Fornecedor")
    elif data.type == "real":
        raise PayableInvalid("Escolha o fornecedor")
    check_classification(
        db,
        categoryId=data.categoryId,
        companyId=data.companyId,
        unitId=data.unitId,
        costCenterId=data.costCenterId,
        paymentMethodId=data.paymentMethodId,
    )
    _period_open(db, data.companyId, data.issueDate)
    if data.documentType == "NF" and (not data.documentNumber or not data.documentDate):
        raise PayableInvalid("Informe o número e a data de emissão da nota")
    # Toda conta tem projeto, até a administrativa (Bruna, testes de 16/11, A3).
    if not data.allocations:
        raise PayableInvalid(PROJECT_REQUIRED)
    _check_allocations(db, data.allocations, data.amount)
    _check_net(data.amount, data.adjustments)

    payable = Payable(
        type=data.type,
        payeeName="Provisão" if data.type == "provisao" and not data.supplierId else None,
        supplier_id=data.supplierId,
        category_id=data.categoryId,
        company_id=data.companyId,
        unit_id=data.unitId,
        cost_center_id=data.costCenterId,
        payment_method_id=data.paymentMethodId,
        issueDate=data.issueDate,
        dueDate=data.dueDate,
        amount=data.amount,
        description=data.description,
        documentType=data.documentType,
        documentNumber=data.documentNumber or None,
        documentDate=data.documentDate,
        barcode=data.barcode or None,
        competence=data.competence or data.dueDate.strftime("%Y-%m"),
        docsReceivedOn=data.docsReceivedOn,
        isTransfer=data.isTransfer,
        notes=data.notes or None,
        created_by_user_id=user.id,
        allocations=[
            PayableAllocation(project_id=a.projectId, amount=a.amount) for a in data.allocations
        ],
        adjustments=_adjustment_rows(data.adjustments),
    )
    db.add(payable)
    db.flush()
    liquid = f" (líquido {format_brl(net_amount(payable))})" if data.adjustments else ""
    audit(
        db,
        payable,
        user,
        f"Lançada: {payable.description} · {format_brl(payable.amount)}{liquid} · "
        f"vence {format_date_br(payable.dueDate)}",
    )
    return payable


def _adjustment_rows(items: Iterable[Any]) -> list[PayableAdjustment]:
    return [
        PayableAdjustment(kind=a.kind, description=a.description, amount=a.amount) for a in items
    ]


def _check_net(amount: Decimal, rows: Iterable[Any]) -> None:
    if adj.net(amount, rows) <= 0:
        raise PayableInvalid(adj.NET_ZERO)


def update(db: Session, payable_id: int, data: PayableUpdate, user: User) -> None:
    apply_update(db, _get(db, payable_id, lock=True), data, user)
    db.commit()


def apply_update(db: Session, payable: Payable, data: PayableUpdate, user: User) -> None:
    """Altera valor, vencimento e descrição na transação aberta, sem commit."""
    if payable.canceledAt is not None:
        raise PayableConflict("Conta cancelada não pode ser alterada")
    if payable.replaced_by_id is not None:
        raise PayableConflict(REPLACED_DETAIL)
    if payable.origin == "connect":
        raise PayableConflict("Lançamento do Connect não é alterado aqui")
    changes = []
    rows = payable.adjustments if data.adjustments is None else data.adjustments
    amount_changed = data.amount != payable.amount
    adjustments_changed = data.adjustments is not None and adj.lines(
        payable.adjustments
    ) != adj.lines(data.adjustments)
    if amount_changed or adjustments_changed:
        if any(a.project.status == "encerrado" for a in payable.allocations):
            raise PayableConflict("Projeto fechado — peça a reabertura a um administrador")
        if payable.items:
            raise PayableConflict(
                "Lançamento com itens: o valor é a soma das pessoas"
                if amount_changed
                else "Lançamento com itens: acréscimos, descontos e impostos não se aplicam"
            )
        _check_net(data.amount, rows)
        active = _active_payments(payable)
        surcharge = sum((p.surcharge for p in active), ZERO)
        discount = sum((p.discount for p in active), ZERO)
        if adj.net(data.amount, rows) + surcharge - discount < paid_amount(payable):
            raise PayableConflict("O novo valor é menor do que já foi pago")
    allocations_changed = data.allocations is not None and _allocation_lines(
        payable.allocations
    ) != sorted((a.projectId, a.amount) for a in data.allocations)
    if allocations_changed and data.allocations is not None:
        # Tirar dinheiro de um projeto fechado também mexe nele: a mesma trava do lançamento.
        if any(a.project.status == "encerrado" for a in payable.allocations):
            raise PayableConflict(CLOSED_PROJECT)
        kept = frozenset(a.project_id for a in payable.allocations)
        _check_allocations(db, data.allocations, data.amount, kept)
    elif amount_changed and len(payable.allocations) > 1:
        raise PayableConflict("Conta com rateio: refaça o rateio para mudar o valor")
    if amount_changed:
        if payable.allocations and not allocations_changed:
            payable.allocations[0].amount = data.amount
        changes.append(f"valor {format_brl(payable.amount)} → {format_brl(data.amount)}")
        payable.amount = data.amount
    if allocations_changed and data.allocations is not None:
        before = _classification_projects(payable.allocations)
        payable.allocations = [
            PayableAllocation(project_id=a.projectId, amount=a.amount) for a in data.allocations
        ]
        db.flush()
        after = _classification_projects(payable.allocations)
        if after != before:  # o mesmo projeto, só com o valor novo, não é mudança de projeto
            changes.append(f"projeto {before} → {after}")
    if adjustments_changed and data.adjustments is not None:
        changes += adj.describe_changes(payable.adjustments, data.adjustments)
        payable.adjustments = _adjustment_rows(data.adjustments)
    if data.dueDate != payable.dueDate:
        before, after = format_date_br(payable.dueDate), format_date_br(data.dueDate)
        changes.append(f"vencimento {before} → {after}")
        payable.dueDate = data.dueDate
    if data.description != payable.description:
        changes.append(f"descrição {payable.description} → {data.description}")
        payable.description = data.description
    changes += _update_unit(db, payable, data)
    changes += _update_classification(db, payable, data)
    changes += _update_document(payable, data)
    changes += _update_extras(payable, data)
    if changes:
        audit(db, payable, user, "Alterada: " + "; ".join(changes))


def _allocation_lines(allocations: Iterable[PayableAllocation]) -> list[tuple[int, Decimal]]:
    return sorted((a.project_id, a.amount) for a in allocations)


def _classification_projects(allocations: Iterable[PayableAllocation]) -> str:
    """'PRJ-1804' ou, no rateio, 'PRJ-1804 R$ 600,00 + PRJ-1790 R$ 400,00'."""
    listed = list(allocations)
    if len(listed) == 1:
        return f"PRJ-{listed[0].project.code}"
    return (
        " + ".join(f"PRJ-{a.project.code} {format_brl(a.amount)}" for a in listed) or "sem projeto"
    )


def _update_unit(db: Session, payable: Payable, data: PayableUpdate) -> list[str]:
    """A unidade, e com ela a empresa (a Nova conta a pagar também não tem campo Empresa)."""
    if "unitId" not in data.model_fields_set or data.unitId in (None, payable.unit_id):
        return []
    unit = _active(db, BusinessUnit, data.unitId, "Unidade")
    if any(a.project.status == "encerrado" for a in payable.allocations):
        raise PayableConflict(CLOSED_PROJECT)
    changes = [f"unidade {payable.unit.name} → {unit.name}"]
    if unit.company_id != payable.company_id:
        # A baixa saiu da conta bancária de uma empresa: a conta não troca de empresa depois dela.
        if payable.payments:
            raise PayableConflict(
                "Conta com baixa não muda de empresa: estorne a baixa antes ou escolha uma "
                "unidade da mesma empresa"
            )
        company = _active(db, Company, unit.company_id, "Empresa")
        _period_open(db, company.id, payable.issueDate)
        changes.append(f"empresa {payable.company.label} → {company.label}")
        payable.company_id = company.id
        payable.company = company
    payable.unit_id = unit.id
    payable.unit = unit
    return changes


def _update_classification(db: Session, payable: Payable, data: PayableUpdate) -> list[str]:
    """Fornecedor, categoria, centro de custo e forma de pagamento, só se vierem na requisição."""
    provided = data.model_fields_set
    changes: list[str] = []
    if "supplierId" in provided and data.supplierId != payable.supplier_id:
        if payable.items:
            raise PayableConflict("Lançamento com itens: o fornecedor não muda aqui")
        if data.supplierId is None:
            if payable.type == "real":
                raise PayableInvalid("Escolha o fornecedor")
            changes.append("fornecedor removido")
            payable.supplier_id = None
        else:
            supplier = _active(db, Supplier, data.supplierId, "Fornecedor")
            changes.append(f"fornecedor {payee_name(payable)} → {supplier.name}")
            payable.supplier_id = supplier.id
            payable.supplier = supplier
            if payable.type == "provisao":
                payable.payeeName = None  # "Provisão" era só o nome enquanto não havia fornecedor
    wanted = [
        (
            "categoryId",
            "category_id",
            "category",
            ExpenseCategory,
            "Plano de contas",
            "plano de contas",
        ),
        ("costCenterId", "cost_center_id", "cost_center", CostCenter, "Centro de custo", "centro"),
        (
            "paymentMethodId",
            "payment_method_id",
            "payment_method",
            PaymentMethod,
            "Forma de pagamento",
            "forma",
        ),
    ]
    for field_name, column, relation, model, label, short in wanted:
        value = getattr(data, field_name)
        if field_name not in provided or value is None or value == getattr(payable, column):
            continue
        if field_name != "paymentMethodId" and any(
            a.project.status == "encerrado" for a in payable.allocations
        ):
            raise PayableConflict("Projeto fechado — peça a reabertura a um administrador")
        record = _active(db, model, value, label)
        if field_name == "categoryId" and record.kind != "despesa":
            raise PayableInvalid("Contas a pagar usam conta de despesa")
        changes.append(f"{short} {getattr(payable, relation).name} → {record.name}")
        setattr(payable, column, record.id)
        setattr(payable, relation, record)
    return changes


def _update_document(payable: Payable, data: PayableUpdate) -> list[str]:
    """Tipo, número e emissão do documento. Nota fiscal exige número e emissão."""
    provided = data.model_fields_set
    kind = data.documentType if data.documentType is not None else payable.documentType
    number = (
        (data.documentNumber or None) if "documentNumber" in provided else payable.documentNumber
    )
    issued = data.documentDate if "documentDate" in provided else payable.documentDate
    if kind == "NF" and (not number or not issued):
        raise PayableInvalid("Informe o número e a data de emissão da nota")
    changes: list[str] = []
    if kind != payable.documentType:
        changes.append(f"documento {payable.documentType} → {kind}")
        payable.documentType = kind
    if number != payable.documentNumber:
        changes.append(f"número do documento {payable.documentNumber or '—'} → {number or '—'}")
        payable.documentNumber = number
    if issued != payable.documentDate:
        before = format_date_br(payable.documentDate) if payable.documentDate else "—"
        after = format_date_br(issued) if issued else "—"
        changes.append(f"emissão do documento {before} → {after}")
        payable.documentDate = issued
    return changes


def _update_extras(payable: Payable, data: PayableUpdate) -> list[str]:
    """Código de barras, competência, documentação recebida, observações e transferência."""
    provided = data.model_fields_set
    changes: list[str] = []
    if "barcode" in provided and (data.barcode or None) != payable.barcode:
        changes.append("código de barras alterado")
        payable.barcode = data.barcode or None
    if "competence" in provided:
        competence = data.competence or payable.dueDate.strftime("%Y-%m")
        if competence != payable.competence:
            changes.append(f"competência {payable.competence or '—'} → {competence}")
            payable.competence = competence
    if "docsReceivedOn" in provided and data.docsReceivedOn != payable.docsReceivedOn:
        before = format_date_br(payable.docsReceivedOn) if payable.docsReceivedOn else "—"
        after = format_date_br(data.docsReceivedOn) if data.docsReceivedOn else "—"
        changes.append(f"documentação recebida em {before} → {after}")
        payable.docsReceivedOn = data.docsReceivedOn
    if "payOn" in provided and data.payOn != payable.payOn:
        before = format_date_br(payable.payOn) if payable.payOn else "—"
        after = format_date_br(data.payOn) if data.payOn else "—"
        changes.append(f"pagar em {before} → {after}")
        payable.payOn = data.payOn
    if "notes" in provided and (data.notes or None) != payable.notes:
        changes.append("observações alteradas")
        payable.notes = data.notes or None
    if data.isTransfer is not None and data.isTransfer != payable.isTransfer:
        changes.append(
            "marcada como transferência" if data.isTransfer else "deixou de ser transferência"
        )
        payable.isTransfer = data.isTransfer
    return changes


def _check_payable(payable: Payable) -> None:
    if payable.type == "provisao":
        raise PayableConflict("Provisão não é paga — substitua pelo lançamento real")
    if payable.origin == "connect":
        raise PayableConflict(CONNECT_PAYMENT_DETAIL)
    if payable.paidByReceipts:
        raise PayableConflict(RECEIPTS_DETAIL)
    if payable.canceledAt is not None:
        raise PayableConflict("Conta cancelada não recebe baixa")


def _check_paid_on(paid_on: date, note: str | None) -> None:
    on = today()
    if paid_on > on:
        raise PayableInvalid("A baixa é o dia em que o dinheiro saiu: não pode ser no futuro")
    if paid_on < on and not (note or "").strip():
        raise PayableInvalid("Baixa com data no passado precisa de observação")


def _bank_account(db: Session, account_id: int, company_id: int) -> BankAccount:
    account = _active(db, BankAccount, account_id, "Conta bancária")
    if account.company_id != company_id:
        raise PayableInvalid("A conta bancária não é da empresa desse lançamento")
    return account


def lock_transaction_id(db: Session, key: str) -> None:
    """Duas baixas ao mesmo tempo com o mesmo ID esperam uma pela outra (só no Postgres; o SQLite
    já grava uma por vez). Sem a espera, as duas leem "ainda não usado" antes de gravar. A trava
    solta no fim da transação."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": key})


def _transaction_used(db: Session, transaction_id: str) -> bool:
    """O mesmo Pix não dá baixa duas vezes. Depois de um estorno, o ID vale de novo; depois do Pix
    devolvido (o dinheiro voltou), não: aquele Pix não paga mais nada (07/12).
    "E0001", "e0001" e "E0001 " são o mesmo ID."""
    key = transaction_id.strip().upper()
    lock_transaction_id(db, key)
    undone = db.query(PayablePayment.reverses_id).filter(
        PayablePayment.reverses_id.isnot(None), PayablePayment.kind == "estorno"
    )
    # todas as empresas: um Pix só paga uma vez (ADR 0029)
    used = db.query(PayablePayment.id).filter(
        func.upper(func.trim(PayablePayment.transactionId)) == key,
        PayablePayment.kind == "pagamento",
        PayablePayment.id.notin_(undone),
    )
    return company_scope.unscoped(used).first() is not None


def pay(db: Session, payable_id: int, data: PaymentCreate, user: User) -> Decimal:
    payable = _get(db, payable_id, lock=True)
    _check_payable(payable)
    _check_paid_on(data.paidOn, data.note)
    _period_open(db, payable.company_id, data.paidOn)
    account = _bank_account(db, data.bankAccountId, payable.company_id)
    _active(db, PaymentMethod, data.paymentMethodId, "Forma de pagamento")
    pending = pending_amount(payable)
    if pending <= 0:
        raise PayableConflict("Essa conta já está paga")
    limit = pending + data.surcharge - data.discount
    if data.amount > limit:
        raise PayableConflict(f"O valor passa do saldo pendente ({format_brl(limit)})")
    if data.transactionId and _transaction_used(db, data.transactionId):
        raise PayableConflict("Esse ID de transação já foi usado em outra baixa")
    payment = PayablePayment(
        payable_id=payable.id,
        paidOn=data.paidOn,
        amount=data.amount,
        surcharge=data.surcharge,
        discount=data.discount,
        bank_account_id=account.id,
        payment_method_id=data.paymentMethodId,
        transactionId=data.transactionId or None,
        note=data.note or None,
        created_by_user_id=user.id,
    )
    db.add(payment)
    audit(
        db,
        payable,
        user,
        f"Baixa de {format_brl(data.amount)} em {format_date_br(data.paidOn)} ({account.label})",
    )
    db.commit()
    db.refresh(payable)
    return pending_amount(payable)


def pay_batch(db: Session, data: BatchPaymentCreate, user: User) -> Decimal:
    """Baixa o pendente de cada conta. Tudo ou nada: uma recusa desfaz o lote inteiro."""
    _check_paid_on(data.paidOn, data.note)
    _active(db, PaymentMethod, data.paymentMethodId, "Forma de pagamento")
    total = ZERO
    # Sempre na mesma ordem, para dois lotes simultâneos não travarem um ao outro.
    for payable_id in sorted(set(data.ids)):
        payable = _get(db, payable_id, lock=True)
        _check_payable(payable)
        _period_open(db, payable.company_id, data.paidOn)
        account = _bank_account(db, data.bankAccountId, payable.company_id)
        pending = pending_amount(payable)
        if pending <= 0:
            raise PayableConflict(f"A conta {payable.description} já está paga")
        db.add(
            PayablePayment(
                payable_id=payable.id,
                paidOn=data.paidOn,
                amount=pending,
                bank_account_id=account.id,
                payment_method_id=data.paymentMethodId,
                note=data.note or None,
                created_by_user_id=user.id,
            )
        )
        audit(
            db,
            payable,
            user,
            f"Baixa em lote: {format_brl(pending)} em {format_date_br(data.paidOn)}",
        )
        total += pending
    db.commit()
    return total


def reverse_payment(
    db: Session, payable_id: int, payment_id: int, data: PaymentReverse, user: User
) -> None:
    _reverse(db, _get(db, payable_id, lock=True), payment_id, data, user)
    db.commit()


def reverse_payments(db: Session, payable_id: int, data: PaymentBatchReverse, user: User) -> None:
    """Estorna as baixas escolhidas da conta, todas ou nenhuma."""
    payable = _get(db, payable_id, lock=True)
    each = PaymentReverse(kind="estorno", reason=data.reason)
    for payment_id in sorted(set(data.paymentIds)):
        _reverse(db, payable, payment_id, each, user)
    db.commit()


def _reverse(
    db: Session,
    payable: Payable,
    payment_id: int,
    data: PaymentReverse,
    user: User,
    *,
    from_connect: bool = False,
) -> None:
    """Anula uma baixa na transação aberta, sem commit. Na conta Do Connect, a baixa que o Connect
    aplicou só se anula quando ele desfez lá (`from_connect`, services/reversals.py), e no dia
    mandado a ele; a que ele recusou se estorna aqui, como antes."""
    original = next((p for p in payable.payments if p.id == payment_id), None)
    if original is None or original.kind != "pagamento":
        raise PayableNotFound
    if payable.origin == "connect" and not from_connect:
        from services import reversals  # reversals usa este módulo

        blocked = reversals.local_reverse_block(db, payable, original.id)
        if blocked:
            raise PayableConflict(blocked)
    if original.id in reversed_ids(payable):
        raise PayableConflict("Essa baixa já foi anulada")
    on = data.on if (data.kind == "devolucao" or from_connect) and data.on else today()
    if on < original.paidOn or on > today():
        raise PayableInvalid("A data precisa estar entre a baixa e hoje")
    # estornar ou devolver mexe no mês da baixa e no mês em que a volta é registrada
    _period_open(db, payable.company_id, original.paidOn)
    _period_open(db, payable.company_id, on)
    db.add(
        PayablePayment(
            payable_id=payable.id,
            kind=data.kind,
            reverses_id=original.id,
            paidOn=on,
            amount=original.amount,
            bank_account_id=original.bank_account_id,
            payment_method_id=original.payment_method_id,
            note=data.reason,
            item_id=original.item_id,
            created_by_user_id=user.id,
        )
    )
    label = "Estorno" if data.kind == "estorno" else "Pix devolvido"
    audit(
        db,
        payable,
        user,
        f"{label} da baixa de {format_date_br(original.paidOn)} "
        f"({format_brl(original.amount)}): {data.reason}",
    )


def cancel(db: Session, payable_id: int, reason: str, user: User) -> None:
    apply_cancel(db, _get(db, payable_id, lock=True), reason, user)
    db.commit()


def apply_cancel(db: Session, payable: Payable, reason: str, user: User) -> None:
    """Cancela na transação aberta, sem commit."""
    if payable.canceledAt is not None:
        raise PayableConflict("Essa conta já está cancelada")
    if payable.replaced_by_id is not None:
        raise PayableConflict(REPLACED_DETAIL)
    if paid_amount(payable) > 0:
        raise PayableConflict("Essa conta tem baixa — estorne antes de cancelar")
    if payable.origin == "connect":
        raise PayableConflict("Lançamento do Connect não é cancelado aqui")
    payable.canceledAt = datetime.now(UTC)
    audit(db, payable, user, f"Cancelada: {reason}")
    _reopen_provisions(db, payable, user)


def get_open_provision(db: Session, payable_id: int) -> Payable:
    provision = _get(db, payable_id)
    if not can_replace(provision):
        raise PayableConflict("Essa conta não é uma provisão em aberto")
    return provision


def replacement_candidates(db: Session, provision: Payable) -> list[Payable]:
    """Contas reais do mesmo projeto, que ainda não substituem outra provisão."""
    projects = [a.project_id for a in provision.allocations]
    if not projects:
        return []
    candidates: list[Payable] = (
        _base_query(db)
        .filter(
            Payable.type == "real",
            Payable.canceledAt.is_(None),
            Payable.allocations.any(PayableAllocation.project_id.in_(projects)),
            ~Payable.replaced_provisions.any(),
        )
        .all()
    )
    return candidates


def _launch_real(db: Session, provision: Payable, data: ProvisionReplace, user: User) -> Payable:
    if data.amount is None or data.supplierId is None:
        raise PayableInvalid("Informe o valor real e o fornecedor")
    _active(db, Supplier, data.supplierId, "Fornecedor")
    # O real nasce com emissão de hoje: mês fechado da empresa não recebe lançamento novo.
    _period_open(db, provision.company_id, today())
    # O real pode ter outro valor: cada projeto segue com a sua proporção, e o resto fica no último.
    allocations = []
    remaining = data.amount
    for index, allocation in enumerate(provision.allocations):
        last = index == len(provision.allocations) - 1
        share = (
            remaining
            if last
            else min(
                remaining,
                (data.amount * allocation.amount / provision.amount).quantize(Decimal("0.01")),
            )
        )
        remaining -= share
        if share > 0:
            allocations.append(PayableAllocation(project_id=allocation.project_id, amount=share))
    real = Payable(
        supplier_id=data.supplierId,
        category_id=provision.category_id,
        company_id=provision.company_id,
        unit_id=provision.unit_id,
        cost_center_id=provision.cost_center_id,
        payment_method_id=provision.payment_method_id,
        issueDate=today(),
        dueDate=provision.dueDate,
        amount=data.amount,
        description=provision.description,
        competence=provision.competence,
        created_by_user_id=user.id,
        allocations=allocations,
    )
    db.add(real)
    db.flush()
    audit(db, real, user, f'Lançada como valor real da provisão "{provision.description}"')
    return real


def replace_provision(db: Session, payable_id: int, data: ProvisionReplace, user: User) -> Payable:
    """A provisão sai do previsto e o real entra no lugar, sem contar duas vezes."""
    provision = _get(db, payable_id, lock=True)
    if not can_replace(provision):
        raise PayableConflict("Essa conta não é uma provisão em aberto")
    if any(a.project.status == "encerrado" for a in provision.allocations):
        raise PayableConflict("Projeto fechado — peça a reabertura a um administrador")
    if data.realId is not None:
        real = _get(db, data.realId, lock=True)
        if real.id not in {c.id for c in replacement_candidates(db, provision)}:
            raise PayableConflict("Essa conta não pode substituir a provisão")
    else:
        real = _launch_real(db, provision, data, user)
    provision.replaced_by_id = real.id
    audit(
        db,
        provision,
        user,
        f"Provisão de {format_brl(provision.amount)} substituída pelo real "
        f'"{real.description}" ({format_brl(real.amount)})',
    )
    db.commit()
    return real


def _reopen_provisions(db: Session, real: Payable, user: User) -> None:
    """Sem a conta real, a provisão volta a contar: o previsto não pode sumir sem aviso."""
    # de qualquer empresa: a provisão não pode ficar presa numa conta que saiu
    replaced = db.query(Payable).filter(Payable.replaced_by_id == real.id).order_by(Payable.id)
    for provision in company_scope.unscoped(replaced).all():
        provision.replaced_by_id = None
        audit(db, provision, user, f'Voltou a valer: a conta real "{real.description}" saiu')


def _classification(payable: Payable) -> str:
    projects = "+".join(f"PRJ-{a.project.code}" for a in payable.allocations) or "sem projeto"
    return f"{projects} / {payable.category.name} / {payable.cost_center.path}"


def _reclassify_amount_and_due(
    db: Session, payable: Payable, data: BatchReclassify, user: User
) -> None:
    """Vencimento e valor passam pela edição da conta: as mesmas travas (valor menor que o pago,
    conta com itens ou com rateio, projeto fechado) e o mesmo histórico."""
    if data.dueDate is None and data.amount is None:
        return
    try:
        apply_update(
            db,
            payable,
            PayableUpdate(
                description=payable.description,
                amount=data.amount if data.amount is not None else payable.amount,
                dueDate=data.dueDate if data.dueDate is not None else payable.dueDate,
            ),
            user,
        )
    except (PayableConflict, PayableInvalid) as exc:
        # Diz qual conta parou o lote: nada é gravado, e a pessoa tira ela da seleção.
        raise type(exc)(f"{payable.description}: {exc}") from exc


def reclassify_batch(db: Session, data: BatchReclassify, user: User) -> int:
    if not (data.projectId or data.categoryId or data.costCenterId or data.dueDate or data.amount):
        raise PayableInvalid("Escolha o que vai mudar")
    project = db.get(Project, data.projectId) if data.projectId else None
    if data.projectId and (project is None or not company_scope.sees_project(db, project)):
        raise PayableInvalid("Projeto não encontrado")
    if project is not None and project.status == "encerrado":
        raise PayableConflict("Projeto fechado — peça a reabertura a um administrador")
    if project is not None and not project.active:
        raise PayableConflict(inactive_project(project))
    category = (
        _active(db, ExpenseCategory, data.categoryId, "Plano de contas")
        if data.categoryId
        else None
    )
    if category is not None and category.kind != "despesa":
        raise PayableInvalid("Contas a pagar usam conta de despesa")
    center = (
        _active(db, CostCenter, data.costCenterId, "Centro de custo") if data.costCenterId else None
    )

    ids = sorted(set(data.ids))
    for payable_id in ids:
        payable = _get(db, payable_id, lock=True)
        if payable.origin == "connect":
            raise PayableConflict("Lançamento do Connect não é reclassificado aqui")
        if payable.canceledAt is not None or payable.replaced_by_id is not None:
            raise PayableConflict(f"A conta {payable.description} já foi encerrada")
        if any(a.project.status == "encerrado" for a in payable.allocations):
            raise PayableConflict("Projeto fechado — peça a reabertura a um administrador")
        if project is not None or category is not None or center is not None:
            before = _classification(payable)
            if project is not None:
                payable.allocations = [PayableAllocation(project=project, amount=payable.amount)]
            if category is not None:
                payable.category = category
            if center is not None:
                payable.cost_center = center
            audit(db, payable, user, f"Reclassificada: {before} → {_classification(payable)}")
        # Depois do projeto: com um projeto só, o valor novo vai inteiro para ele.
        _reclassify_amount_and_due(db, payable, data, user)
    db.commit()
    return len(ids)


def edit_batch(db: Session, data: BatchEdit, user: User) -> int:
    """Edição em lote, conta por conta (Bruno, 18/11, como na tela antiga "Edição em Lote"): cada
    linha marcada muda descrição, fornecedor, valor, vencimento, pagar em, competência e observação,
    pela mesma edição da conta (as mesmas travas e o mesmo histórico). Uma linha recusada para o
    lote inteiro: nada é gravado, e a mensagem diz qual conta foi."""
    ids = [row.id for row in data.rows]
    if len(set(ids)) != len(ids):
        raise PayableInvalid("A mesma conta aparece duas vezes")
    # Na ordem do id: duas edições em lote ao mesmo tempo travam as contas na mesma ordem.
    for row in sorted(data.rows, key=lambda r: r.id):
        payable = _get(db, row.id, lock=True)
        fields = row.model_dump(exclude={"id"}, exclude_unset=True)
        try:
            apply_update(db, payable, PayableUpdate(**fields), user)
        except (PayableConflict, PayableInvalid) as exc:
            raise type(exc)(f"{payable.description}: {exc}") from exc
    db.commit()
    return len(ids)


def _next_month(day: date) -> date:
    """Mesmo dia no mês seguinte; dia que não existe vira o último do mês."""
    first_of_next = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    last_of_next = (first_of_next + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return first_of_next.replace(day=min(day.day, last_of_next.day))


def duplicate_batch(db: Session, ids: list[int], user: User) -> int:
    """Cópia para o mês seguinte, sem baixas e sem os dados do documento do mês anterior."""
    unique = sorted(set(ids))
    for payable_id in unique:
        source = _get(db, payable_id)
        if source.origin == "connect":
            raise PayableConflict("Lançamento do Connect não é duplicado aqui")
        if any(a.project.status == "encerrado" for a in source.allocations):
            raise PayableConflict("Projeto fechado — peça a reabertura a um administrador")
        # A cópia nasce com emissão de hoje: mês fechado da empresa não recebe lançamento novo.
        _period_open(db, source.company_id, today())
        due = _next_month(source.dueDate)
        copy = Payable(
            type=source.type,
            origin=source.origin,
            supplier_id=source.supplier_id,
            payeeName=source.payeeName,
            category_id=source.category_id,
            company_id=source.company_id,
            unit_id=source.unit_id,
            cost_center_id=source.cost_center_id,
            payment_method_id=source.payment_method_id,
            issueDate=today(),
            dueDate=due,
            amount=source.amount,
            description=source.description,
            documentType=source.documentType,
            competence=due.strftime("%Y-%m"),
            isTransfer=source.isTransfer,
            notes=source.notes,
            created_by_user_id=user.id,
            allocations=[
                PayableAllocation(project_id=a.project_id, amount=a.amount)
                for a in source.allocations
            ],
            adjustments=_adjustment_rows(source.adjustments),
            items=[
                PayableItem(
                    name=i.name,
                    documentType=i.documentType,
                    amount=i.amount,
                    # O bruto do RPA se repete; nota, emissão e pesquisa são do mês original.
                    grossAmount=i.grossAmount,
                    invoiceStatus="Pendente" if i.documentType == "NF" else None,
                )
                for i in source.items
            ],
        )
        db.add(copy)
        db.flush()
        audit(db, copy, user, f"Criada como cópia da conta {source.description}")
    db.commit()
    return len(unique)


def delete_batch(db: Session, ids: list[int], user: User) -> int:
    payables = [_get(db, payable_id, lock=True) for payable_id in sorted(set(ids))]
    with_payment = [p for p in payables if paid_amount(p) > 0]
    if with_payment:
        raise PayableConflict(f"{len(with_payment)} títulos têm baixa — estorne antes de excluir")
    if any(p.origin == "connect" for p in payables):
        raise PayableConflict("Lançamento do Connect não é excluído aqui")
    if any(p.replaced_by_id is not None for p in payables):
        raise PayableConflict(REPLACED_DETAIL)
    now = datetime.now(UTC)
    for payable in payables:
        payable.deletedAt = now
        audit(db, payable, user, f"Excluída: {payable.description} ({format_brl(payable.amount)})")
        _reopen_provisions(db, payable, user)
    db.commit()
    return len(payables)


def reference(db: Session) -> dict[str, Any]:
    def active(model: type[Any]) -> Any:
        return db.query(model).filter(model.active.is_(True)).order_by(model.name)

    return {
        # as telas mostram a empresa pelo apelido, como no sistema antigo (Pesquise+, 24/11)
        "companies": [{"id": c.id, "name": c.label} for c in active(Company)],
        "units": [
            {"id": u.id, "name": u.name, "companyId": u.company_id} for u in active(BusinessUnit)
        ],
        "costCenters": [
            {"id": c.id, "name": c.name, "code": c.code, "parentId": c.parent_id, "label": c.label}
            for c in sorted(
                active(CostCenter).all(), key=lambda c: (c.code is None, c.code or "", c.name)
            )
        ],
        "categories": db.query(ExpenseCategory)
        .filter(ExpenseCategory.active.is_(True))
        .order_by(ExpenseCategory.code)
        .all(),
        "customers": active(Customer).all(),
        "paymentMethods": active(PaymentMethod).all(),
        "bankAccounts": [
            {"id": b.id, "name": b.name, "legacyCode": b.legacyCode, "companyId": b.company_id}
            for b in active(BankAccount)
        ],
        "suppliers": active(Supplier).all(),
        "projects": _projects_with_connect(
            db, company_scope.visible_projects(db, db.query(Project)).order_by(Project.code).all()
        ),
        "taxRates": _tax_rates(db),
    }


def _projects_with_connect(db: Session, projects: list[Project]) -> list[dict[str, Any]]:
    """Os projetos com a empresa e, no que veio do P+ Connect, o que veio de lá (só leitura aqui;
    ADR 0031): a tela mostra a etiqueta, o filtro de origem e trava o que é do Connect."""
    ids = [p.connect_project_id for p in projects if p.connect_project_id is not None]
    refs = (
        {
            r.connect_project_id: r
            for r in db.query(ProjectRef).filter(ProjectRef.connect_project_id.in_(ids))
        }
        if ids
        else {}
    )
    out = []
    for p in projects:
        ref = refs.get(p.connect_project_id) if p.connect_project_id is not None else None
        out.append(
            {
                "id": p.id,
                "code": p.code,
                "title": p.title,
                "status": p.status,
                "projectType": p.projectType,
                "hasIncentive": p.hasIncentive,
                "incentiveDays": p.incentiveDays,
                "active": p.active,
                "customerId": p.customer_id,
                "unitId": p.unit_id,
                "costCenterId": p.cost_center_id,
                "notes": p.notes,
                "legacyCode": p.legacyCode,
                "companyId": p.company_id,
                "connect": None
                if p.connect_project_id is None
                else {
                    "projectId": p.connect_project_id,
                    **(
                        {
                            "code": ref.code,
                            "roc": ref.roc,
                            "status": ref.status,
                            "clientCode": ref.clientCode,
                            "clientName": ref.clientName,
                            "startDate": ref.startDate,
                            "finishDate": ref.finishDate,
                            "paymentTermDays": ref.paymentTermDays,
                            "valuePerInterview": ref.valuePerInterview,
                            "budget": ref.budget,
                            "syncedAt": ref.syncedAt,
                        }
                        if ref is not None
                        else {}
                    ),
                },
            }
        )
    return out


def _tax_rates(db: Session) -> list[dict[str, Any]]:
    # tax_rates usa as exceções deste módulo: importar no topo faria um ciclo
    from services import tax_rates

    return [row for row in tax_rates.list_rates(db) if row["code"] not in tax_rates.RPA_ONLY]


# ---- Início ----


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _screen_of(link: str) -> str:
    """A tela de um link do Início ("/contas-a-pagar?conta=1" → "contas-a-pagar")."""
    return link.split("?", 1)[0].strip("/").split("/", 1)[0]


def home_summary(db: Session, blocked: frozenset[str] = frozenset()) -> dict[str, Any]:
    """O resumo do Início. `blocked`: as telas bloqueadas para a pessoa, cujos avisos não vêm
    (o aviso levaria a "Tela não liberada"; o servidor barra, não só a tela)."""
    on = today()
    # shortcut: lê todos os títulos não cancelados; limitar por data quando o histórico crescer.
    payables = (
        _base_query(db).filter(Payable.canceledAt.is_(None), Payable.replaced_by_id.is_(None)).all()
    )
    open_payables = [p for p in payables if pending_amount(p) > 0]
    by_situation: dict[str, list[Payable]] = {}
    for payable in open_payables:
        by_situation.setdefault(situation(payable, on), []).append(payable)

    overdue = by_situation.get("vencido", []) + by_situation.get("devolvido", [])
    week_end = on + timedelta(days=7)
    next_seven = [p for p in open_payables if p.type == "real" and on <= p.dueDate <= week_end]

    attention: list[dict[str, str]] = []
    if overdue:
        attention.append(
            {
                "kind": "vencidas",
                "title": _plural(len(overdue), "conta a pagar vencida", "contas a pagar vencidas"),
                "text": f"{format_brl(sum((pending_amount(p) for p in overdue), ZERO))} em atraso",
                "link": "/contas-a-pagar?indicador=vencidos&modo=tudo",
                "action": "Ver contas",
            }
        )
    for payable in by_situation.get("hoje", []):
        late = " · documentação atrasada" if docs_late(payable) else ""
        attention.append(
            {
                "kind": "hoje",
                "title": f"Vence hoje: {payable.description}",
                "text": f"{payee_name(payable)} · {format_brl(pending_amount(payable))}{late}",
                "link": f"/contas-a-pagar?conta={payable.id}",
                "action": "Abrir",
            }
        )
    for payable in by_situation.get("devolvido", []):
        attention.append(
            {
                "kind": "devolvida",
                "title": f"Pix devolvido: {payee_name(payable)}",
                "text": f"{format_brl(pending_amount(payable))} precisa ser pago de novo",
                "link": f"/contas-a-pagar?conta={payable.id}",
                "action": "Abrir",
            }
        )
    from_connect = [p for p in open_payables if p.origin == "connect"]
    if from_connect:
        total = sum((pending_amount(p) for p in from_connect), ZERO)
        attention.append(
            {
                "kind": "connect",
                "title": _plural(
                    len(from_connect),
                    "lançamento de entrevistadores do Connect para pagar",
                    "lançamentos de entrevistadores do Connect para pagar",
                ),
                "text": f"{format_brl(total)} · aprovados na Conferência do Connect",
                "link": "/contas-a-pagar?aba=connect&modo=tudo",
                "action": "Abrir",
            }
        )
    # a Conferência do Connect é de quem vê todas as empresas (ADR 0029) e tem a tela liberada
    if company_scope.allowed(db) is None and "conferencia-connect" not in blocked:
        # import preguiçoso: services/connect_review importa este módulo
        from services import connect_review

        waiting, waiting_amount = connect_review.pending_count(db, connect_review.launched_from())
        if waiting:
            attention.append(
                {
                    "kind": "conferencia-connect",
                    "title": _plural(
                        waiting,
                        "lançamento do Connect esperando aprovação",
                        "lançamentos do Connect esperando aprovação",
                    ),
                    "text": f"{format_brl(waiting_amount)} · confira antes de Contas a pagar",
                    # todas as datas: o aviso conta tudo o que espera, e a tela abre no dia de hoje
                    "link": "/conferencia-connect?modo=tudo",
                    "action": "Conferir",
                }
            )
    provisions_due = [
        p for p in open_payables if p.type == "provisao" and p.dueDate <= on + timedelta(days=10)
    ]
    if provisions_due:
        title = (
            "1 provisão vence em até 10 dias"
            if len(provisions_due) == 1
            else f"{len(provisions_due)} provisões vencem em até 10 dias"
        )
        attention.append(
            {
                "kind": "provisoes",
                "title": title,
                "text": "Troque pelo valor real quando chegar",
                "link": "/contas-a-pagar?aba=provisoes&modo=tudo",
                "action": "Ver",
            }
        )

    def week(label: str, start: date | None, end: date) -> dict[str, Any]:
        inside = [
            p for p in open_payables if (start is None or p.dueDate >= start) and p.dueDate <= end
        ]
        return {
            "label": label,
            "outflow": sum((pending_amount(p) for p in inside), ZERO),
            "provision": sum((pending_amount(p) for p in inside if p.type == "provisao"), ZERO),
        }

    cashflow = [week("Atrasadas", None, on - timedelta(days=1))]
    for index in range(4):
        start = on + timedelta(days=index * 7)
        end = start + timedelta(days=6)
        label = f"{start.strftime('%d/%m')} a {end.strftime('%d/%m')}"
        cashflow.append(week(label, start, end))

    upcoming = sorted(open_payables, key=lambda p: p.dueDate)[:8]
    return {
        "today": on,
        "overdue": {
            "value": sum((pending_amount(p) for p in overdue), ZERO),
            "count": len(overdue),
        },
        "nextSevenDays": {
            "value": sum((pending_amount(p) for p in next_seven), ZERO),
            "count": len(next_seven),
        },
        "payablesBadge": sum(len(by_situation.get(s, [])) for s in BADGE_SITUATIONS),
        "attention": [item for item in attention if _screen_of(item["link"]) not in blocked],
        "cashflow": cashflow,
        "upcoming": [
            {
                "id": p.id,
                "type": p.type,
                "payee": payee_name(p),
                "description": p.description,
                "dueDate": p.dueDate,
                "situation": situation(p, on),
                "pending": pending_amount(p),
            }
            for p in upcoming
        ],
    }
