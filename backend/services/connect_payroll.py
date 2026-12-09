"""A folha do Connect em Contas a pagar (spec contas-a-pagar, "Do Connect"; antecipada em 03/12).

Para cada projeto do Connect ligado a um projeto de Cadastros, lê os itens a pagar do projeto
inteiro, grava no espelho (`connect_payable_items`) e monta o **lançamento agrupado "Do Connect"**:
um por projeto × data de pagamento, com uma linha por pessoa. A chave do lançamento fica em
`payables.importKey` (`connect:<projeto do Connect>:<data>`), que não repete: rodar de novo só
acerta valores e pessoas.

- O valor de cada pessoa é a parte do Financeiro (`amount − advanceCovered`) das entrevistas a
  pagar lançadas a partir de `CONNECT_PAYROLL_FROM`. O adiantamento a pagar entra como outra linha
  da pessoa, "Adiantamento", na conta do vencimento dele (fase 1, decisão do Bruno de 03/12),
  menos para quem ainda tem entrevista de antes do corte sem baixa no Connect (Q79).
  Sem essa data a folha não roda: o que o sistema antigo já pagou continua "a pagar" no Connect
  até a virada e seria pago de novo.
- A conta é sempre refeita a partir do espelho, então o que a conciliação gravou nele também chega.
- Projeto sem unidade ou centro de custo em Cadastros espera: a conta entra quando o financeiro
  completar o cadastro (decisão do Bruno, 03/12). Projeto encerrado também espera (Q74). O que
  espera nem é lido: desde 04/12 todo projeto do Connect entra em Cadastros (uns 1.400 em
  produção), e ler todos a cada rodada passaria do limite de chamadas do Connect. O primeiro
  read do projeto pronto traz tudo dele, adiantamentos inclusive.
- Conta com baixa não é recalculada; conta nova não entra com o mês de hoje fechado.
- Só lê o Connect; a baixa continua pelo PDF de comprovantes, travada até a virada.
- Só o item **aprovado na Conferência do Connect** entra na conta (reunião de 03/12,
  `services/connect_review.py`). O que chegou ou mudou no Connect depois da aprovação espera a
  próxima; o devolvido ou removido sai da conta na hora, sem esperar ninguém.
- Leitura e gravação separadas: nenhuma chamada ao Connect com transação aberta.
- Com o feed de eventos ligado (fase 2), a rodada periódica não relê os adiantamentos de todo
  projeto: o evento `advances.changed` relê o projeto avisado e a leitura completa do dia relê
  todos (`services/connect_events.py`).
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.text import format_brl
from models.connect_payable_item import ConnectPayableItem
from models.payable import Payable, PayableAllocation, PayableEvent, PayableItem
from models.project_ref import ProjectRef
from models.reference import BusinessUnit, ExpenseCategory, PaymentMethod, Project
from services import period_lock, sheet_marks
from services.connect_gateway import ConnectAdvance, ConnectGateway, ConnectPayable
from services.connect_sync import (
    SINCE_MARGIN,
    SyncConflict,
    apply_advance,
    apply_item,
    retire_missing_advances,
)
from services.payable import today

logger = logging.getLogger(__name__)

# Decisões do Bruno de 03/12: toda folha do Connect no 006.047 (Ps_Entrevistador). A forma de
# pagamento ainda vai ser confirmada (Q73); até lá, PIX, como os entrevistadores recebem.
CATEGORY_CODE = "006.047"
PAYMENT_METHOD = "PIX"

ZERO = Decimal("0")
# o que entra na conta: só o que está a pagar (pago, adiantamento inteiro e devolvido ficam fora)
IN_PAYROLL = ("a_pagar",)
FISCAL = {"NF": "NF", "RPA": "RPA"}
INVOICE = {"received": "Recebida", "pending": "Pendente"}
ADVANCE = "Adiantamento"  # o tipo da linha do adiantamento na conta (coluna Nota)


@dataclass
class PayrollSync:
    """O que uma rodada fez, para o log (só números)."""

    read: int = 0  # itens novos ou mudados que o Connect devolveu
    created: int = 0  # contas novas em Contas a pagar
    updated: int = 0  # contas que mudaram de valor, de pessoas ou de cadastro
    waiting: int = 0  # projetos do Connect esperando unidade e centro de custo, ou encerrados
    frozen: int = 0  # contas com baixa ou de mês fechado: não recalculadas
    held: int = 0  # pessoas com o adiantamento fora da conta: entrevista de antes do corte (Q79)
    # a rodada leu o Connect e gravou o espelho; sem CONNECT_PAYROLL_FROM ou sem o plano de contas,
    # não, e a conferência diária não roda sobre o espelho velho (C6 da revisão de 04/12)
    ran: bool = False


@dataclass
class _Linked:
    """Um projeto ligado, como estava no banco antes de ler o Connect (só ids: a transação da
    leitura é fechada antes das chamadas)."""

    project_id: int
    ref_id: int
    connect_id: int
    since: datetime | None
    people: set[tuple[date, int]]  # (vencimento, pessoa) aprovado e a pagar no espelho
    named: set[tuple[date, int]]  # (vencimento, pessoa) que já tem linha na conta
    # itens do espelho esperando a Conferência do Connect, ("entrevista" | "adiantamento", id no
    # Connect): não entram em conta nesta rodada, então não pedem nome nem nota ao Connect
    waiting: set[tuple[str, int]] = field(default_factory=set)
    items: list[ConnectPayable] = field(default_factory=list)
    # None: não relidos nesta rodada (o feed de eventos ligado traz o `advances.changed`)
    advances: list[ConnectAdvance] | None = None
    names: dict[int, str] = field(default_factory=dict)
    # None: não relida nesta rodada, as linhas guardam o que já tinham
    fiscal: dict[int, tuple[str | None, str | None]] | None = None


def _key(connect_id: int, due: date) -> str:
    return f"connect:{connect_id}:{due.isoformat()}"


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _start(launched_from: date) -> datetime:
    """O dia de corte como o espelho guarda o dia do lançamento: o Connect manda só a data
    (`launchedOn`, o dia em São Paulo) e o cliente a grava como meia-noite UTC."""
    return datetime.combine(launched_from, time.min, tzinfo=UTC)


def _since(db: Session, ref_id: int) -> datetime | None:
    last = (
        db.query(ConnectPayableItem.connectUpdatedAt)
        .filter_by(project_ref_id=ref_id)
        .order_by(ConnectPayableItem.connectUpdatedAt.desc())
        .limit(1)
        .scalar()
    )
    return _as_utc(last) - SINCE_MARGIN if last else None


def account_description(project: Project) -> str:
    """A descrição da conta Do Connect em Contas a pagar; a Conferência mostra a mesma."""
    return f"Entrevistadores do Connect · {project.code} {project.title}"[:255]


def ready_for_payroll(project: Project) -> bool:
    """Com unidade e centro de custo, e não encerrado: só esse projeto a folha lê e a conferência
    diária confere (S1 da revisão de 04/12)."""
    return (
        project.unit_id is not None
        and project.cost_center_id is not None
        and project.status != "encerrado"
    )


def _connect_payables(db: Session, connect_id: int) -> list[Payable]:
    return (
        db.query(Payable)
        .filter(Payable.origin == "connect", Payable.importKey.like(f"connect:{connect_id}:%"))
        .all()
    )


def _mirror(db: Session, ref_id: int, launched_from: date) -> list[ConnectPayableItem]:
    return (
        db.query(ConnectPayableItem)
        .filter(
            ConnectPayableItem.project_ref_id == ref_id,
            ConnectPayableItem.status.in_(IN_PAYROLL),
            ConnectPayableItem.amount > 0,
            ConnectPayableItem.launchedAt >= _start(launched_from),
        )
        .all()
    )


def approved(row: ConnectPayableItem) -> bool:
    """Aprovado na Conferência do Connect com o valor e o vencimento de agora: o item que mudou
    no Connect depois da aprovação volta a esperar (e sai da conta até a nova aprovação)."""
    return (
        row.approved_at is not None
        and row.approved_amount is not None
        and Decimal(row.approved_amount) == Decimal(row.amount)
        and row.approved_due == row.dueOn
    )


def _linked(
    db: Session, incremental: bool, launched_from: date, only: set[int] | None
) -> tuple[list[_Linked], int]:
    """Os projetos prontos para a folha, e quantos ligados esperam (nem são lidos no Connect)."""
    query = (
        db.query(Project, ProjectRef)
        .join(ProjectRef, ProjectRef.connect_project_id == Project.connect_project_id)
        .filter(Project.connect_project_id.isnot(None))
    )
    if only is not None:
        query = query.filter(ProjectRef.connect_project_id.in_(only))
    rows = query.order_by(Project.id).all()
    ready = [(project, ref) for project, ref in rows if ready_for_payroll(project)]
    linked = []
    for project, ref in ready:
        mirror = _mirror(db, ref.id, launched_from)
        linked.append(
            _Linked(
                project_id=project.id,
                ref_id=ref.id,
                connect_id=ref.connect_project_id,
                since=_since(db, ref.id) if incremental else None,
                people={(row.dueOn, row.connect_interviewer_id) for row in mirror if approved(row)},
                named={
                    (payable.dueDate, item.connect_interviewer_id)
                    for payable in _connect_payables(db, ref.connect_project_id)
                    for item in payable.items
                },
                waiting={_mirror_key(row) for row in mirror if not approved(row)},
            )
        )
    return linked, len(rows) - len(ready)


def _mirror_key(row: ConnectPayableItem) -> tuple[str, int]:
    if row.kind == "adiantamento":
        return ("adiantamento", int(row.connect_advance_id))
    return ("entrevista", int(row.connect_interview_id))


def _read(
    connect: ConnectGateway,
    linked: list[_Linked],
    incremental: bool,
    launched_from: date,
    advances: bool,
    fiscal_for: set[int],
) -> None:
    """Toda a leitura do Connect, antes de gravar: os itens que mudaram, os adiantamentos (o
    `/advances` vem inteiro, sem `updatedSince`) e, para quem entra numa conta pela primeira vez
    (ou uma vez por dia, para todos), o nome e a situação fiscal. `fiscal_for`: projetos do
    Connect cuja situação fiscal é relida agora (o aviso `interviewer.fiscal_changed`)."""
    start = _start(launched_from)
    for project in linked:
        project.items = connect.list_project_payables(
            project.connect_id, status=None, updated_since=project.since
        )
        if advances or project.since is None:
            # o projeto lido pela primeira vez (acabou de ficar pronto) traz os adiantamentos já
            project.advances = connect.list_advances(project.connect_id)
        # o que já espera a Conferência do Connect não entra em conta nesta rodada: sem ele, o
        # adiantamento esperando (o `/advances` vem inteiro) pediria nome e nota a cada rodada
        lines = (
            project.people
            | {
                (i.due_on, i.interviewer_id)
                for i in project.items
                if i.status == "to_pay"
                and _as_utc(i.launched_at) >= start
                and ("entrevista", i.interview_id) not in project.waiting
            }
            | {
                (a.due_on, a.interviewer_id)
                for a in project.advances or []
                if a.status == "to_pay"
                and _as_utc(a.launched_at) >= start
                and ("adiantamento", a.advance_id) not in project.waiting
            }
        )
        missing = {person for _, person in (lines if not incremental else lines - project.named)}
        if not missing and project.connect_id not in fiscal_for:
            continue
        if missing:
            project.names = connect.interviewer_names(sorted(missing))
        project.fiscal = {
            row.interviewerId: (row.fiscalModel, row.invoiceStatus)
            for row in connect.fiscal_status(project.connect_id).items
        }


def _fresh(db: Session, items: list[ConnectPayable]) -> list[ConnectPayable]:
    """Só o que o espelho ainda não tem: a margem da leitura devolve de novo os últimos itens."""
    if not items:
        return []
    known = dict(
        db.query(ConnectPayableItem.connect_interview_id, ConnectPayableItem.connectUpdatedAt)
        .filter(ConnectPayableItem.connect_interview_id.in_([i.interview_id for i in items]))
        .all()
    )
    return [
        i
        for i in items
        if i.interview_id not in known or _as_utc(i.updated_at) > _as_utc(known[i.interview_id])
    ]


def _fresh_advances(db: Session, advances: list[ConnectAdvance]) -> list[ConnectAdvance]:
    """O mesmo para o adiantamento, que vem inteiro a cada rodada."""
    if not advances:
        return []
    known = dict(
        db.query(ConnectPayableItem.connect_advance_id, ConnectPayableItem.connectUpdatedAt)
        .filter(ConnectPayableItem.connect_advance_id.in_([a.advance_id for a in advances]))
        .all()
    )
    return [
        a
        for a in advances
        if a.advance_id not in known or _as_utc(a.updated_at) > _as_utc(known[a.advance_id])
    ]


Line = tuple[int, bool]  # (pessoa, é o adiantamento): uma linha da conta


Rows = tuple[list[ConnectPayableItem], list[ConnectPayableItem]]  # (na folha, adiantamento retido)


def payroll_rows_by_ref(db: Session, ref_ids: list[int], launched_from: date) -> dict[int, Rows]:
    """Por projeto do espelho: os itens que a folha leva em conta, aprovados ou não, e os
    adiantamentos deixados de fora (Q79). A Conferência do Connect mostra os mesmos itens.

    O adiantamento fica de fora para quem tem entrevista de antes do corte ainda sem baixa no
    Connect (a pagar, ou coberta pelo adiantamento): o Connect usa o adiantamento nas entrevistas
    sem baixa, da mais antiga para a mais nova, e não sabe do que o sistema antigo pagou, então ele
    pode ter coberto entrevista já paga lá e não ser descontado de nada aqui."""
    if not ref_ids:
        return {}
    start = _start(launched_from)
    old = {
        (int(ref), int(person))
        for ref, person in db.query(
            ConnectPayableItem.project_ref_id, ConnectPayableItem.connect_interviewer_id
        )
        .filter(
            ConnectPayableItem.project_ref_id.in_(ref_ids),
            ConnectPayableItem.kind == "entrevista",
            ConnectPayableItem.status.in_(("a_pagar", "adiantamento")),
            ConnectPayableItem.launchedAt < start,
        )
        .distinct()
    }
    found: dict[int, Rows] = {ref: ([], []) for ref in ref_ids}
    rows = (
        db.query(ConnectPayableItem)
        .filter(
            ConnectPayableItem.project_ref_id.in_(ref_ids),
            ConnectPayableItem.status.in_(IN_PAYROLL),
            ConnectPayableItem.amount > 0,
            ConnectPayableItem.launchedAt >= start,
        )
        .order_by(ConnectPayableItem.id)
        # o item que outra transação acabou de aprovar (ou mudar) é relido, não o da memória
        .populate_existing()
    )
    for row in rows:
        ref = int(row.project_ref_id)
        kept, held = found[ref]
        person = int(row.connect_interviewer_id)
        (held if row.kind == "adiantamento" and (ref, person) in old else kept).append(row)
    return found


def _groups(
    db: Session, ref_id: int, launched_from: date
) -> tuple[dict[date, tuple[dict[Line, Decimal], date]], set[int], dict[date, Decimal]]:
    """{vencimento: ({linha: valor}, dia do lançamento mais antigo)} a partir dos itens
    aprovados do espelho: as entrevistas de cada pessoa somam numa linha e o adiantamento dela fica
    noutra. Devolve também quem teve o adiantamento deixado de fora (Q79) e, por vencimento, quanto
    espera a Conferência do Connect."""
    rows, held_rows = payroll_rows_by_ref(db, [ref_id], launched_from)[ref_id]
    held = {int(row.connect_interviewer_id) for row in held_rows}
    groups: dict[date, tuple[dict[Line, Decimal], date]] = {}
    waiting: dict[date, Decimal] = {}
    for row in rows:
        if not approved(row):
            waiting[row.dueOn] = waiting.get(row.dueOn, ZERO) + Decimal(row.amount)
            continue  # espera a Conferência do Connect
        person, advance = int(row.connect_interviewer_id), row.kind == "adiantamento"
        launched = _as_utc(row.launchedAt).date()  # meia-noite UTC = o dia em São Paulo
        lines, first = groups.get(row.dueOn, ({}, launched))
        lines[(person, advance)] = lines.get((person, advance), ZERO) + Decimal(row.amount)
        groups[row.dueOn] = (lines, min(first, launched))
    return groups, held, waiting


def _line(item: PayableItem) -> Line:
    return (int(item.connect_interviewer_id), item.documentType == ADVANCE)


def _payee(count: int) -> str:
    return f"{count} entrevistador" if count == 1 else f"{count} entrevistadores"


def _fill_items(payable: Payable, lines: dict[Line, Decimal], linked: _Linked) -> None:
    """As linhas da conta (as entrevistas de cada pessoa e, à parte, o adiantamento dela),
    mexendo só no que mudou."""
    current = {_line(item): item for item in payable.items}
    known = {line[0]: item.name for line, item in current.items()}
    for (person, advance), amount in sorted(lines.items()):
        item = current.pop((person, advance), None)
        if item is None:
            item = PayableItem(
                connect_interviewer_id=person, documentType=ADVANCE if advance else "Sem NF"
            )
            payable.items.append(item)
        name = linked.names.get(person) or item.name or known.get(person)
        item.name = (name or f"Entrevistador nº {person}")[:200]
        item.amount = amount
        if advance:
            continue  # adiantamento não tem nota
        if linked.fiscal is not None:
            model, invoice = linked.fiscal.get(person, (None, None))
            item.documentType = FISCAL.get(model or "", "Sem NF")
            item.invoiceStatus = INVOICE.get(invoice or "") if item.documentType == "NF" else None
    for gone in current.values():
        payable.items.remove(gone)


def _event(payable: Payable, text: str, user_id: int | None = None) -> None:
    # sem usuário: o histórico mostra "P+ Connect" (services/payable.py, SYSTEM_NAME)
    payable.events.append(PayableEvent(user_id=user_id, text=text[:500]))


@dataclass(frozen=True)
class Approval:
    """A aprovação de um lançamento que acabou de acontecer na Conferência do Connect: o evento da
    conta desse vencimento sai com o nome de quem aprovou."""

    due: date
    user_id: int


APPROVED = "Aprovada na Conferência do Connect"


def _rebuild(
    db: Session,
    linked: _Linked,
    refs: tuple[ExpenseCategory, PaymentMethod],
    launched_from: date,
    result: PayrollSync,
    approval: Approval | None = None,
) -> None:
    project = db.get(Project, linked.project_id)
    if project is None or not ready_for_payroll(project):
        result.waiting += 1  # mudou durante as chamadas ao Connect: a próxima rodada vê
        return
    unit = db.get(BusinessUnit, project.unit_id)
    assert unit is not None  # FK
    category, method = refs
    description = account_description(project)
    # a mesma trava da baixa (services/payable.py, _get): conta em pagamento espera a baixa acabar
    existing = {
        p.importKey: p
        for p in db.query(Payable)
        .filter(
            Payable.origin == "connect",
            Payable.importKey.like(f"connect:{linked.connect_id}:%"),
        )
        .with_for_update(of=Payable)
        .populate_existing()
    }
    groups, held, waiting = _groups(db, linked.ref_id, launched_from)
    result.held += len(held)
    dues = set(groups) | {p.dueDate for p in existing.values()}
    for due in sorted(dues):
        lines, launched = groups.get(due, ({}, due))
        total = sum(lines.values(), ZERO)
        people = len({person for person, _ in lines})
        payable = existing.get(_key(linked.connect_id, due))
        approver = approval.user_id if approval and approval.due == due else None
        # o que saiu da conta por ter mudado depois da aprovação espera a conferência: não sumiu
        review = (
            f"; {format_brl(waiting[due])} espera a Conferência do Connect"
            if waiting.get(due)
            else ""
        )
        if payable is None:
            if total <= 0:
                continue
            # como o lançamento à mão: o mês fechado é o do lançamento, que é hoje
            if period_lock.is_closed(db, unit.company_id, today()):
                result.frozen += 1
                continue
            payable = Payable(
                type="real",
                origin="connect",
                importKey=_key(linked.connect_id, due),
                category_id=category.id,
                payment_method_id=method.id,
                issueDate=today(),
                dueDate=due,
                competence=launched.strftime("%Y-%m"),
                amount=total,
                allocations=[PayableAllocation(project_id=project.id, amount=total)],
            )
            db.add(payable)
            if approver is not None:
                _event(payable, f"{APPROVED}: {_payee(people)}, {format_brl(total)}", approver)
            else:
                _event(payable, f"Lançada pelo P+ Connect: {_payee(people)}, {format_brl(total)}")
            result.created += 1
        elif payable.deletedAt is not None:
            continue
        elif payable.payments:
            # como a edição à mão, que não olha o mês fechado: só a baixa trava a conta (Q77)
            result.frozen += 1
            continue
        elif total <= 0:
            # tudo devolvido ou removido no Connect: a conta sai das contas sem ser apagada, com o
            # valor e as pessoas que tinha
            if payable.canceledAt is None:
                payable.canceledAt = datetime.now(UTC)
                _event(
                    payable,
                    "Cancelada pelo P+ Connect: tudo o que estava nela mudou e espera a "
                    f"Conferência do Connect ({format_brl(waiting[due])})"
                    if waiting.get(due)
                    else "Cancelada pelo P+ Connect: as entrevistas saíram da folha",
                )
                result.updated += 1
                sheet_marks.mark_outdated(
                    db,
                    payable,
                    payable.canceledAt,
                    "A conta foi cancelada pelo P+ Connect depois da planilha de pagamento: não "
                    "pague por ela",
                    "Uma conta Do Connect foi cancelada pelo P+ Connect depois da planilha: não "
                    "pague por ela.",
                )
            continue
        else:
            current = {_line(i): Decimal(i.amount) for i in payable.items}
            moved = (payable.unit_id, payable.cost_center_id, payable.description) != (
                unit.id,
                project.cost_center_id,
                description,
            )
            if approver is not None and (payable.canceledAt is not None or current != lines):
                before = (
                    "cancelada"
                    if payable.canceledAt is not None
                    else format_brl(Decimal(payable.amount))
                )
                _event(payable, f"{APPROVED}: {before} → {format_brl(total)}", approver)
            elif payable.canceledAt is not None:
                _event(payable, f"Voltou pelo P+ Connect: {format_brl(total)}")
            elif current != lines:
                before = format_brl(Decimal(payable.amount))
                _event(payable, f"Mudou no P+ Connect: {before} → {format_brl(total)}{review}")
            elif moved:
                _event(payable, "Mudou o cadastro do projeto: unidade, centro de custo ou nome")
            result.updated += payable.canceledAt is not None or current != lines or moved
            if payable.canceledAt is not None or current != lines:
                # a planilha já baixada tem outro valor ou outras pessoas (regra 8 do spec)
                sheet_marks.mark_outdated(
                    db,
                    payable,
                    datetime.now(UTC),
                    "A conta mudou no P+ Connect depois da planilha de pagamento: baixe a planilha "
                    "de novo e pague só quem ainda não recebeu",
                    "Uma conta Do Connect mudou no P+ Connect depois da planilha. Baixe a planilha "
                    "de novo e pague só quem ainda não recebeu.",
                )
            payable.canceledAt = None
            payable.amount = total
            for allocation in payable.allocations:
                allocation.amount = total
        # sem baixa a conta segue o cadastro do projeto, como no lançamento
        payable.company_id = unit.company_id
        payable.unit_id = unit.id
        payable.cost_center_id = project.cost_center_id
        payable.description = description
        payable.payeeName = _payee(people)
        _fill_items(payable, lines, linked)


def _refs(db: Session, warn: bool) -> tuple[ExpenseCategory, PaymentMethod] | None:
    categories = db.query(ExpenseCategory).filter_by(code=CATEGORY_CODE, active=True).all()
    # "PIX" como no sistema antigo; sem ele, "Pix" (o cadastro dos dados de demonstração)
    methods = (
        db.query(PaymentMethod)
        .filter(func.lower(PaymentMethod.name) == PAYMENT_METHOD.lower(), PaymentMethod.active)
        .order_by(PaymentMethod.id)
        .all()
    )
    method = next((m for m in methods if m.name == PAYMENT_METHOD), methods[0] if methods else None)
    if len(categories) != 1 or method is None:
        if warn:
            logger.warning(
                "Folha do Connect parada: plano de contas %s (%d achados) ou forma %s ausente",
                CATEGORY_CODE,
                len(categories),
                PAYMENT_METHOD,
            )
        return None
    return categories[0], method


def payroll_refs(db: Session) -> tuple[ExpenseCategory, PaymentMethod] | None:
    """O plano de contas e a forma de pagamento da folha, para a Conferência do Connect."""
    return _refs(db, warn=False)


def rebuild_project(
    db: Session,
    *,
    project_id: int,
    ref_id: int,
    connect_id: int,
    refs: tuple[ExpenseCategory, PaymentMethod],
    launched_from: date,
    names: dict[int, str],
    fiscal: dict[int, tuple[str | None, str | None]],
    approval: Approval,
) -> PayrollSync:
    """Refaz as contas de um projeto a partir do espelho, na mesma transação da aprovação da
    Conferência do Connect. `names` e `fiscal` foram lidos do Connect antes de abrir a transação."""
    result = PayrollSync()
    linked = _Linked(
        project_id=project_id,
        ref_id=ref_id,
        connect_id=connect_id,
        since=None,
        people=set(),
        named=set(),
        names=names,
        fiscal=fiscal,
    )
    _rebuild(db, linked, refs, launched_from, result, approval)
    return result


def sync_payroll(
    db: Session,
    connect: ConnectGateway,
    *,
    incremental: bool = True,
    launched_from: date | None = None,
    only: set[int] | None = None,
    advances: bool = True,
    fiscal_for: set[int] | None = None,
) -> PayrollSync:
    """Uma rodada: lê o banco, fecha a transação, lê o Connect e grava espelho e contas numa
    transação só. `incremental=False` relê todos os itens, nomes e notas (uma vez por dia).
    `launched_from` é o `CONNECT_PAYROLL_FROM`: sem ele, nada entra. `only` limita aos projetos do
    Connect avisados por evento (fase 2); `advances=False` não relê os adiantamentos, que então
    ficam como estão no espelho. `fiscal_for` relê a situação fiscal desses projetos do Connect
    (fase 3: a nota enviada ou o NF/RPA trocado no Connect)."""
    result = PayrollSync()
    full = not incremental
    if launched_from is None:
        if full:
            logger.warning("Folha do Connect parada: falta CONNECT_PAYROLL_FROM")
        return result
    refs = _refs(db, warn=full)
    if refs is None:
        db.rollback()
        return result
    linked, result.waiting = _linked(db, incremental, launched_from, only)
    db.commit()  # nada de chamada ao Connect com transação aberta
    read_at = datetime.now(UTC)
    _read(connect, linked, incremental, launched_from, advances, fiscal_for or set())
    try:
        for project in linked:
            ref = db.get(ProjectRef, project.ref_id)
            assert ref is not None
            fresh = _fresh(db, project.items)
            fresh_advances = _fresh_advances(db, project.advances or [])
            result.read += len(fresh) + len(fresh_advances)
            for item in fresh:
                apply_item(db, ref, item)
            for advance in fresh_advances:
                apply_advance(db, ref, advance)
            db.flush()
            if project.advances is not None:  # sem a lista inteira, nada se dá como apagado
                retire_missing_advances(
                    db, ref, {a.advance_id for a in project.advances}, read_at=read_at
                )
            _rebuild(db, project, refs, launched_from, result)
        db.commit()
    except IntegrityError as exc:
        # duas rodadas criaram a mesma conta ao mesmo tempo: a próxima acerta
        db.rollback()
        raise SyncConflict from exc
    result.ran = True
    return result
