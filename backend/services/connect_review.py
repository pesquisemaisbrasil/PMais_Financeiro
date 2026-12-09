"""Conferência do Connect (reunião com o financeiro de 03/12; decisões do Bruno de 04/12).

A folha do Connect não vira conta a pagar sozinha. Cada **lançamento**, um projeto do Connect ×
data de pagamento com as entrevistas e os adiantamentos das pessoas, espera aqui até o financeiro
**aprovar o lançamento inteiro**. Só o aprovado entra na conta "Do Connect" de Contas a pagar
(`services/connect_payroll.py`), e o histórico dela diz quem aprovou e quando.

- O que não foi aprovado fica esperando. O financeiro fala com quem lançou, e a correção feita no
  Connect chega pela folha e muda o lançamento sozinha. Nada é escrito no Connect (Q66, 03/12).
- O lançamento já aprovado que muda no Connect (item novo, outro valor, outra data) volta para cá
  com o que mudou; o resto continua na conta. O devolvido ou removido sai da conta na hora.
- Para saber com quem falar, o detalhe mostra a supervisão do projeto. Ela e os nomes das pessoas
  são lidos do Connect na hora e nunca gravados.
- Aprovar confere a impressão digital do que a pessoa viu: se o lançamento mudou desde que ela
  abriu, nada é aprovado (409). Nenhuma chamada ao Connect com transação aberta.
- Só quem vê todas as empresas usa a conferência, como os comprovantes do Connect (ADR 0029).
- Com a folha desligada (`CONNECT_PAYROLL_ENABLED`), o espelho para de seguir o Connect: a
  conferência fica parada, como a folha (`launched_from`).
"""

import hashlib
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, selectinload

from core import config
from models.connect_payable_item import ConnectPayableItem
from models.payable import Payable
from models.project_ref import ProjectRef
from models.reference import BusinessUnit, Company, CostCenter, Project
from models.user import User
from services import connect_payroll, period_lock
from services.connect_gateway import ConnectGateway, ConnectRefused, ConnectUnavailable
from services.payable import today

logger = logging.getLogger(__name__)

ZERO = Decimal("0.00")  # a soma vazia sai como 0.00, como as outras

NOT_FOUND = (
    "Este lançamento não está mais esperando aprovação: ele já foi aprovado ou saiu da folha do "
    "P+ Connect."
)
CHANGED = "O lançamento mudou no P+ Connect desde que você abriu. Confira de novo antes de aprovar."
PAYROLL_OFF = (
    "A folha do P+ Connect ainda não está ligada (falta a data do primeiro lançamento). Fale com o "
    "administrador."
)
NO_REFS = (
    "A conta não pode ser criada: falta o plano de contas 006.047 (Ps_Entrevistador) ou a forma de "
    "pagamento PIX em Cadastros."
)
NOT_READY = (
    "O projeto precisa de unidade e centro de custo em Cadastros, e não pode estar encerrado, "
    "para a conta entrar em Contas a pagar."
)
FROZEN = (
    "A conta Do Connect deste vencimento já tem baixa e não muda mais. O que mudou no P+ Connect "
    "fica de fora: fale com o desenvolvimento."
)
CLOSED = (
    "O mês de hoje está fechado na empresa do projeto: conta nova não entra até ele ser reaberto."
)
RETRY = "Outra atualização do P+ Connect acabou de mexer neste projeto: tente de novo."
REFUSED = (
    "O P+ Connect recusou a leitura das pessoas deste projeto e nada foi aprovado. Fale com o "
    "administrador."
)
# o Postgres desfez a transação por espera de trava: outra atualização mexia nos mesmos itens
LOCK_CODES = {"40P01", "40001", "55P03"}
CONNECT_DOWN = (
    "O P+ Connect não respondeu e os nomes das pessoas não chegaram. Nada foi aprovado: tente de "
    "novo em alguns minutos."
)


def launched_from() -> date | None:
    """O dia de corte da folha, ou None com a folha desligada: sem a folha o espelho não acompanha
    o Connect (aviso ignorado, rodada parada), e aprovar o que ficou nele pagaria em dobro com o
    sistema antigo (operations/virada-do-connect.md, voltar atrás)."""
    return config.CONNECT_PAYROLL_FROM if config.CONNECT_PAYROLL_ENABLED else None


class ReviewNotFound(Exception):
    pass


class ReviewConflict(Exception):
    """Recusa com a mensagem para a pessoa (409)."""


@dataclass
class _Group:
    project: Project
    ref: ProjectRef
    due: date
    rows: list[ConnectPayableItem]  # o que a folha leva em conta, aprovado ou não
    held: list[ConnectPayableItem]  # adiantamentos retidos (Q79) deste vencimento


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _key(connect_id: int, due: date) -> str:
    return f"connect:{connect_id}:{due.isoformat()}"


def fingerprint(rows: list[ConnectPayableItem]) -> str:
    """O que a pessoa viu: os itens, os valores, os vencimentos e a versão de cada um no Connect."""
    parts = sorted(
        f"{row.id}:{Decimal(row.amount):.2f}:{row.dueOn.isoformat()}:"
        f"{_as_utc(row.connectUpdatedAt).isoformat()}"
        for row in rows
    )
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


def _ready(db: Session, only: int | None = None) -> list[tuple[Project, ProjectRef]]:
    """Os projetos ligados e prontos para a folha (com unidade e centro de custo, não
    encerrados): só deles a conta pode entrar."""
    query = (
        db.query(Project, ProjectRef)
        .join(ProjectRef, ProjectRef.connect_project_id == Project.connect_project_id)
        .filter(Project.connect_project_id.isnot(None))
    )
    if only is not None:
        query = query.filter(ProjectRef.connect_project_id == only)
    return [
        (project, ref)
        for project, ref in query.order_by(Project.id).all()
        if connect_payroll.ready_for_payroll(project)
    ]


def _groups(
    db: Session, launched_from: date, only: int | None = None, due: date | None = None
) -> list[_Group]:
    """Os lançamentos com algum item esperando aprovação."""
    ready = _ready(db, only)
    by_ref = connect_payroll.payroll_rows_by_ref(db, [ref.id for _, ref in ready], launched_from)
    groups: list[_Group] = []
    for project, ref in ready:
        rows, held = by_ref[ref.id]
        dues: dict[date, list[ConnectPayableItem]] = {}
        for row in rows:
            dues.setdefault(row.dueOn, []).append(row)
        for day, group_rows in dues.items():
            if due is not None and day != due:
                continue
            if all(connect_payroll.approved(row) for row in group_rows):
                continue
            groups.append(
                _Group(project, ref, day, group_rows, [r for r in held if r.dueOn == day])
            )
    return groups


def _one(db: Session, connect_id: int, due: date, launched_from: date | None) -> _Group:
    if launched_from is None:
        raise ReviewNotFound
    linked = (
        db.query(Project)
        .join(ProjectRef, ProjectRef.connect_project_id == Project.connect_project_id)
        .filter(ProjectRef.connect_project_id == connect_id)
        .first()
    )
    if linked is not None and not connect_payroll.ready_for_payroll(linked):
        # perdeu a unidade ou o centro de custo, ou foi encerrado, depois que a tela abriu
        raise ReviewConflict(NOT_READY)
    found = _groups(db, launched_from, only=connect_id, due=due)
    if not found:
        raise ReviewNotFound
    return found[0]


def _payable(db: Session, connect_id: int, due: date, lock: bool = False) -> Payable | None:
    query = db.query(Payable).filter(
        Payable.origin == "connect",
        Payable.importKey == _key(connect_id, due),
        Payable.deletedAt.is_(None),
    )
    if lock:
        # a mesma trava da baixa: com uma baixa em andamento, a aprovação espera e vê a baixa
        query = query.with_for_update(of=Payable).populate_existing()
    return query.first()


def _payables(db: Session, groups: list[_Group]) -> dict[str, Payable]:
    """As contas dos lançamentos da lista numa consulta só, com as baixas."""
    keys = [_key(group.ref.connect_project_id, group.due) for group in groups]
    if not keys:
        return {}
    return {
        payable.importKey: payable
        for payable in db.query(Payable)
        .options(selectinload(Payable.payments))
        .filter(
            Payable.origin == "connect",
            Payable.importKey.in_(keys),
            Payable.deletedAt.is_(None),
        )
    }


@dataclass
class _Cache:
    """O que a lista repete de um lançamento para outro: o nome e o mês fechado de cada empresa."""

    companies: dict[int, str]
    closed: dict[int, bool]


def _blocked(db: Session, group: _Group, payable: Payable | None, cache: _Cache) -> str | None:
    """Por que a aprovação não chegaria à conta: a conta já tem baixa, ou o mês está fechado."""
    if payable is not None and payable.payments:
        return FROZEN
    if payable is None and group.project.unit_id is not None:
        unit = db.get(BusinessUnit, group.project.unit_id)
        if unit is not None:
            if unit.company_id not in cache.closed:
                cache.closed[unit.company_id] = period_lock.is_closed(db, unit.company_id, today())
            if cache.closed[unit.company_id]:
                return CLOSED
    return None


def _summary(db: Session, group: _Group, payable: Payable | None, cache: _Cache) -> dict[str, Any]:
    pending = [row for row in group.rows if not connect_payroll.approved(row)]
    unit = db.get(BusinessUnit, group.project.unit_id) if group.project.unit_id else None
    company = None
    if unit is not None:
        if unit.company_id not in cache.companies:
            found = db.get(Company, unit.company_id)
            cache.companies[unit.company_id] = found.name if found else ""
        company = cache.companies[unit.company_id] or None
    live = payable is not None and payable.canceledAt is None
    return {
        "connectProjectId": int(group.ref.connect_project_id),
        "dueOn": group.due,
        "projectId": group.project.id,
        "projectCode": group.project.code,
        "projectTitle": group.project.title,
        "companyName": company,
        # o que a conta é em Contas a pagar (pedido do Bruno, 09/12)
        "description": connect_payroll.account_description(group.project),
        "people": len({int(row.connect_interviewer_id) for row in group.rows}),
        "interviews": sum(1 for row in group.rows if row.kind == "entrevista"),
        "advances": sum(1 for row in group.rows if row.kind == "adiantamento"),
        "amount": sum((Decimal(row.amount) for row in group.rows), ZERO),
        "pendingAmount": sum((Decimal(row.amount) for row in pending), ZERO),
        "pendingItems": len(pending),
        # nova: nada dela está em Contas a pagar; mudou: a conta existe e algo mudou no Connect
        "situation": (
            "mudou" if live or any(row.approved_at is not None for row in group.rows) else "nova"
        ),
        "firstLaunchedOn": min(_as_utc(row.launchedAt).date() for row in group.rows),
        "lastChangeAt": max(_as_utc(row.connectUpdatedAt) for row in group.rows),
        "payableId": payable.id if live and payable is not None else None,
        "blocked": _blocked(db, group, payable, cache),
    }


def list_pending(db: Session, launched_from: date | None) -> dict[str, Any]:
    """Os lançamentos esperando aprovação, do vencimento mais próximo para o mais longe."""
    if launched_from is None:
        return {"ready": False, "items": []}
    groups = _groups(db, launched_from)
    payables = _payables(db, groups)
    cache = _Cache({}, {})
    items = [
        _summary(db, group, payables.get(_key(group.ref.connect_project_id, group.due)), cache)
        for group in groups
    ]
    items.sort(key=lambda row: (row["dueOn"], row["projectCode"], row["connectProjectId"]))
    return {"ready": True, "items": items}


def pending_count(db: Session, launched_from: date | None) -> tuple[int, Decimal]:
    """Para o Início: quantos lançamentos esperam e quanto eles somam."""
    if launched_from is None:
        return 0, ZERO
    groups = _groups(db, launched_from)
    total = sum(
        (
            Decimal(row.amount)
            for group in groups
            for row in group.rows
            if not connect_payroll.approved(row)
        ),
        ZERO,
    )
    return len(groups), total


def _person_situation(rows: list[ConnectPayableItem]) -> str:
    if all(connect_payroll.approved(row) for row in rows):
        return "aprovada"
    return "mudou" if any(row.approved_at is not None for row in rows) else "nova"


def _account(db: Session, group: _Group, summary: dict[str, Any]) -> dict[str, Any]:
    """Como o lançamento entra (ou já está) em Contas a pagar: descrição, plano de contas, forma,
    unidade, centro de custo e competência. A conta que já existe manda; sem ela, é o que a folha
    usaria ao criar (competência = o mês da entrevista mais antiga)."""
    refs = connect_payroll.payroll_refs(db)
    project = group.project
    unit = db.get(BusinessUnit, project.unit_id) if project.unit_id else None
    center = db.get(CostCenter, project.cost_center_id) if project.cost_center_id else None
    payable = db.get(Payable, summary["payableId"]) if summary["payableId"] else None
    return {
        "description": payable.description
        if payable is not None and payable.description
        else connect_payroll.account_description(project),
        "category": f"{refs[0].code} {refs[0].name}" if refs else None,
        "paymentMethod": refs[1].name if refs else None,
        "unit": unit.name if unit else None,
        "costCenter": " ".join(p for p in (center.code, center.name) if p) if center else None,
        "competence": payable.competence
        if payable is not None and payable.competence
        else summary["firstLaunchedOn"].strftime("%Y-%m"),
    }


def detail(
    db: Session, connect: ConnectGateway, connect_id: int, due: date, launched_from: date | None
) -> dict[str, Any]:
    """O lançamento com as pessoas, a nota de cada uma e a supervisão do projeto. Os nomes e a
    supervisão vêm do Connect na hora; sem o Connect, a tela mostra o número da pessoa."""
    group = _one(db, connect_id, due, launched_from)
    summary = _summary(db, group, _payable(db, connect_id, due), _Cache({}, {}))
    summary["fingerprint"] = fingerprint(group.rows)
    summary["account"] = _account(db, group, summary)
    by_person: dict[int, list[ConnectPayableItem]] = {}
    for row in group.rows:
        by_person.setdefault(int(row.connect_interviewer_id), []).append(row)
    people = {
        person: {
            "interviewerId": person,
            "interviews": sum(1 for row in rows if row.kind == "entrevista"),
            "interviewsAmount": sum(
                (Decimal(row.amount) for row in rows if row.kind == "entrevista"), ZERO
            ),
            "advanceAmount": sum(
                (Decimal(row.amount) for row in rows if row.kind == "adiantamento"), ZERO
            ),
            "amount": sum((Decimal(row.amount) for row in rows), ZERO),
            "situation": _person_situation(rows),
        }
        for person, rows in sorted(by_person.items())
    }
    summary["heldAdvances"] = len(group.held)
    db.commit()  # nada de chamada ao Connect com transação aberta

    names: dict[int, str] = {}
    fiscal: dict[int, tuple[str | None, str | None]] = {}
    available = True
    try:
        names = connect.interviewer_names(sorted(people))
        fiscal = {
            row.interviewerId: (row.fiscalModel, row.invoiceStatus)
            for row in connect.fiscal_status(connect_id).items
        }
    except (ConnectUnavailable, ConnectRefused):
        available = False
    # a equipe só diz com quem falar: sem ela, a aprovação continua (ela lê só nomes e notas)
    team = None
    team_available = True
    try:
        team = connect.project_team(connect_id)
    except (ConnectUnavailable, ConnectRefused):
        team_available = False
    for person, line in people.items():
        line["name"] = names.get(person)
        if available:
            model, invoice = fiscal.get(person, (None, None))
            document = connect_payroll.FISCAL.get(model or "", "Sem NF")
            line["document"] = document
            line["invoice"] = (
                connect_payroll.INVOICE.get(invoice or "") if document == "NF" else None
            )
        else:
            line["document"] = None
            line["invoice"] = None
    summary["peopleLines"] = list(people.values())
    summary["connectAvailable"] = available
    summary["teamAvailable"] = team_available
    summary["supervision"] = (
        {
            "coordinator": team.coordinator.name if team.coordinator else None,
            "supervisors": [
                {"name": member.name, "responsible": bool(member.responsible)}
                for member in team.supervisors
            ],
        }
        if team is not None
        else None
    )
    return summary


def approve(
    db: Session,
    connect: ConnectGateway,
    connect_id: int,
    due: date,
    seen: str,
    user: User,
    launched_from: date | None,
) -> dict[str, Any]:
    """Aprova o lançamento inteiro e já monta a conta "Do Connect" na mesma transação, com o evento
    de quem aprovou. Lê os nomes e a nota no Connect antes de abrir a transação: sem eles a conta
    entraria com o número da pessoa no lugar do nome, então o Connect fora do ar não aprova."""
    if launched_from is None:
        raise ReviewConflict(PAYROLL_OFF)
    group = _one(db, connect_id, due, launched_from)
    if fingerprint(group.rows) != seen:
        raise ReviewConflict(CHANGED)
    people = sorted({int(row.connect_interviewer_id) for row in group.rows})
    ids = [row.id for row in group.rows]
    db.commit()  # nada de chamada ao Connect com transação aberta

    try:
        names = connect.interviewer_names(people)
        fiscal = {
            row.interviewerId: (row.fiscalModel, row.invoiceStatus)
            for row in connect.fiscal_status(connect_id).items
        }
    except ConnectRefused as exc:
        # recusa (escopo, rota): repetir não adianta, ao contrário do Connect fora do ar
        raise ReviewConflict(REFUSED) from exc

    try:
        refs = connect_payroll.payroll_refs(db)
        if refs is None:
            raise ReviewConflict(NO_REFS)
        # trava os itens vistos: a folha que muda um deles agora espera esta aprovação acabar, e
        # a que mudou antes já aparece na releitura
        # sempre na mesma ordem, como a folha: duas transações não se travam em ordem inversa
        db.query(ConnectPayableItem).filter(ConnectPayableItem.id.in_(ids)).order_by(
            ConnectPayableItem.id
        ).with_for_update().all()
        ready = _ready(db, connect_id)
        if not ready:
            raise ReviewConflict(NOT_READY)
        project, ref = ready[0]
        rows, _ = connect_payroll.payroll_rows_by_ref(db, [ref.id], launched_from)[ref.id]
        rows = [row for row in rows if row.dueOn == due]
        pending = [row for row in rows if not connect_payroll.approved(row)]
        if not pending:
            raise ReviewNotFound
        if fingerprint(rows) != seen:
            raise ReviewConflict(CHANGED)
        payable = _payable(db, connect_id, due, lock=True)
        blocked = _blocked(db, _Group(project, ref, due, rows, []), payable, _Cache({}, {}))
        if blocked:
            raise ReviewConflict(blocked)
        now = datetime.now(UTC)
        for row in pending:
            row.approved_amount = row.amount
            row.approved_due = row.dueOn
            row.approved_at = now
            row.approved_by_id = user.id
        db.flush()
        connect_payroll.rebuild_project(
            db,
            project_id=project.id,
            ref_id=ref.id,
            connect_id=connect_id,
            refs=refs,
            launched_from=launched_from,
            names=names,
            fiscal=fiscal,
            approval=connect_payroll.Approval(due, user.id),
        )
        db.flush()
        payable = _payable(db, connect_id, due)
        # a conta não entrou ou não mudou (o mês fechou, ou uma baixa chegou no meio): nada fica
        # aprovado sem estar na conta
        if payable is None:
            raise ReviewConflict(CLOSED)
        if payable.payments or payable.canceledAt is not None:
            raise ReviewConflict(FROZEN)
        result = {
            "payableId": payable.id,
            "amount": Decimal(payable.amount),
            "people": len({int(item.connect_interviewer_id) for item in payable.items}),
            "dueOn": due,
        }
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ReviewConflict(RETRY) from exc
    except OperationalError as exc:
        db.rollback()
        code = getattr(exc.orig, "pgcode", None) or getattr(exc.orig, "sqlstate", None)
        if code in LOCK_CODES:
            raise ReviewConflict(RETRY) from exc
        raise
    except Exception:
        db.rollback()
        raise
    # só números e ids: o log nunca leva nome
    logger.info(
        "Conferência do Connect: lançamento %s aprovado pelo usuário %d (%d itens)",
        _key(connect_id, due),
        user.id,
        len(pending),
    )
    return result
