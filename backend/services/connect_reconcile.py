"""A conferência diária do espelho com o P+ Connect (fase 2 da integração, spec
integracao-com-o-connect).

Roda na leitura completa do dia (`core/dispatcher.py`), logo depois da folha. Para cada projeto
ligado a Cadastros com item a pagar ou baixa nos últimos 30 dias, conta e soma por situação o
espelho (`connect_payable_items`) e o que o Connect devolve agora: `GET /payables` de todas as
situações e `/advances`. A diferença vira uma linha em Divergências (`connect_reconciliation_diffs`)
e nada é corrigido sozinho.

- Só projetos ligados e prontos para a folha (unidade, centro de custo, não encerrado): neles a
  folha mantém o espelho do projeto inteiro. Nos outros, o espelho só tem as pessoas lidas nos
  comprovantes, e a confirmação da baixa relê o Connect antes de pagar.
- O que mudou no Connect nos últimos 10 minutos fica para a conferência seguinte: o aviso pode
  ainda não ter chegado ao espelho.
- O adiantamento apagado no Connect some de `/advances` e fica "cancelado" aqui: não conta.
- Só números e situações: nenhum nome, chave ou id de pessoa na mensagem nem no log.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import exists, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.text import format_brl
from models.connect_payable_item import ConnectPayableItem
from models.connect_reconciliation import ConnectReconciliationDiff
from models.project_ref import ProjectRef
from models.reference import Project
from models.user import User
from services.connect_gateway import ConnectAdvance, ConnectGateway, ConnectPayable
from services.connect_payroll import ready_for_payroll
from services.connect_sync import ADVANCE_STATUS, STATUS, SyncConflict
from services.payable import today

logger = logging.getLogger(__name__)

WINDOW = timedelta(days=30)
RECENT = timedelta(minutes=10)
ZERO = Decimal("0")
# a referência da linha em Divergências (a da baixa recusada é o `paymentRef`)
REF_PREFIX = "conferencia-"
CODE = "conferencia_diaria"
# o que se compara, na ordem da mensagem. O adiantamento cancelado fica fora: o apagado no Connect
# some de `/advances` e fica "cancelado" aqui
LABELS = {
    ("entrevista", "a_pagar"): "entrevistas a pagar",
    ("entrevista", "pago"): "entrevistas pagas",
    ("entrevista", "adiantamento"): "entrevistas cobertas pelo adiantamento",
    ("entrevista", "cancelado"): "entrevistas removidas",
    ("adiantamento", "a_pagar"): "adiantamentos a pagar",
    ("adiantamento", "pago"): "adiantamentos pagos",
}

Key = tuple[str, int]  # (entrevista | adiantamento, id no Connect)
Seen = dict[Key, tuple[str, Decimal]]  # a situação, como o espelho a escreve, e o valor
Summary = dict[tuple[str, str], tuple[int, Decimal]]  # (tipo, situação): (quantos, soma)


@dataclass
class _Project:
    ref_id: int
    connect_id: int
    here: Seen
    payables: list[ConnectPayable] = field(default_factory=list)
    advances: list[ConnectAdvance] = field(default_factory=list)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _active(db: Session, day: date) -> list[tuple[int, int]]:
    """(projeto do espelho, projeto do Connect) ligados a Cadastros, prontos para a folha e com
    movimento recente."""
    moving = exists().where(
        ConnectPayableItem.project_ref_id == ProjectRef.id,
        or_(ConnectPayableItem.status == "a_pagar", ConnectPayableItem.paidOn >= day - WINDOW),
    )
    rows = (
        db.query(ProjectRef.id, ProjectRef.connect_project_id, Project)
        .join(Project, Project.connect_project_id == ProjectRef.connect_project_id)
        .filter(moving)
        .order_by(ProjectRef.id)
        .all()
    )
    return [
        (int(ref), int(connect)) for ref, connect, project in rows if ready_for_payroll(project)
    ]


def _here(db: Session, ref_id: int) -> Seen:
    rows = db.query(
        ConnectPayableItem.kind,
        ConnectPayableItem.connect_interview_id,
        ConnectPayableItem.connect_advance_id,
        ConnectPayableItem.status,
        ConnectPayableItem.amount,
    ).filter(ConnectPayableItem.project_ref_id == ref_id)
    return {
        (kind, int(interview if kind == "entrevista" else advance)): (status, Decimal(amount))
        for kind, interview, advance, status, amount in rows
    }


def _there(project: _Project, started: datetime) -> tuple[Seen, set[Key]]:
    """O que o Connect devolveu, na língua do espelho, e o que mudou lá agora há pouco."""
    seen: Seen = {}
    recent: set[Key] = set()
    for payable in project.payables:
        key = ("entrevista", payable.interview_id)
        # a parte do Financeiro, como o espelho guarda (`apply_item`)
        seen[key] = (STATUS.get(payable.status, "cancelado"), payable.net_amount)
        if _as_utc(payable.updated_at) >= started - RECENT:
            recent.add(key)
    for advance in project.advances:
        key = ("adiantamento", advance.advance_id)
        seen[key] = (ADVANCE_STATUS.get(advance.status, "cancelado"), advance.amount)
        if _as_utc(advance.updated_at) >= started - RECENT:
            recent.add(key)
    return seen, recent


def _summary(seen: Seen, skip: set[Key]) -> Summary:
    out: Summary = {}
    for key, (status, amount) in seen.items():
        if key in skip:
            continue
        count, total = out.get((key[0], status), (0, ZERO))
        out[(key[0], status)] = (count + 1, total + amount)
    return out


def _message(day: date, here: Summary, there: Summary) -> str | None:
    parts = []
    for key, label in LABELS.items():
        mine, theirs = here.get(key, (0, ZERO)), there.get(key, (0, ZERO))
        if mine != theirs:
            parts.append(
                f"{label}: aqui {mine[0]} ({format_brl(mine[1])}), "
                f"no Connect {theirs[0]} ({format_brl(theirs[1])})"
            )
    if not parts:
        return None
    return f"Conferência de {day:%d/%m/%Y}: " + "; ".join(parts) + "."


def _record(db: Session, ref_id: int, day: date, message: str) -> None:
    """Uma linha aberta por projeto: a conferência seguinte atualiza a mesma."""
    row = (
        db.query(ConnectReconciliationDiff)
        .filter_by(project_ref_id=ref_id, resolvedAt=None)
        .with_for_update()
        .first()
    )
    if row is None:
        row = ConnectReconciliationDiff(project_ref_id=ref_id, firstSeenOn=day)
        db.add(row)
    elif row.firstSeenOn < day:
        message = f"{message} Diferença vista desde {row.firstSeenOn:%d/%m/%Y}."
    row.lastSeenOn = day
    row.message = message[:500]


def reconcile(db: Session, connect: ConnectGateway, day: date | None = None) -> int:
    """Uma conferência. Devolve quantos projetos tiveram diferença. Lê o banco, fecha a transação,
    lê o Connect e só então grava; o Connect fora do ar levanta e nada é gravado."""
    day = day or today()
    started = datetime.now(UTC)
    projects = [_Project(ref, connect_id, _here(db, ref)) for ref, connect_id in _active(db, day)]
    db.commit()  # nada de chamada ao Connect com transação aberta
    for project in projects:
        project.payables = connect.list_project_payables(project.connect_id, status=None)
        project.advances = connect.list_advances(project.connect_id)
    found = 0
    for project in projects:
        there, recent = _there(project, started)
        message = _message(day, _summary(project.here, recent), _summary(there, recent))
        if message is not None:
            found += 1
            _record(db, project.ref_id, day, message)
    try:
        db.commit()
    except IntegrityError as exc:  # outra instância gravou a mesma linha agora
        db.rollback()
        raise SyncConflict from exc
    if found:
        logger.warning(
            "Conferência diária com o Connect: %d de %d projetos com diferença (Divergências)",
            found,
            len(projects),
        )
    return found


def divergences(db: Session, project_id: int | None = None) -> list[dict[str, object]]:
    """As diferenças da conferência, no formato da lista de Divergências."""
    query = (
        db.query(ConnectReconciliationDiff, ProjectRef, User.name)
        .join(ProjectRef, ProjectRef.id == ConnectReconciliationDiff.project_ref_id)
        .outerjoin(User, User.id == ConnectReconciliationDiff.resolved_by_id)
    )
    if project_id is not None:
        query = query.filter(ConnectReconciliationDiff.project_ref_id == project_id)
    return [
        {
            "kind": "conferencia",
            "paymentRef": f"{REF_PREFIX}{diff.id}",
            "projectId": project.id,
            "projectTitle": project.title,
            "batchId": None,
            "receiptId": None,
            "page": None,
            "keyMasked": None,
            "amount": None,
            "paidOn": None,
            "code": CODE,
            "message": diff.message,
            "resolvedAt": diff.resolvedAt,
            "resolvedBy": resolver,
            "resolutionNote": diff.resolutionNote,
        }
        for diff, project, resolver in query.order_by(ConnectReconciliationDiff.id.desc()).all()
    ]


def open_for_update(db: Session, ref: str) -> ConnectReconciliationDiff | None:
    """A diferença pela referência da lista (`conferencia-<id>`), travada para marcar."""
    number = ref.removeprefix(REF_PREFIX)
    if not number.isdecimal():  # "²" é dígito, mas o int() não o aceita
        return None
    return (
        db.query(ConnectReconciliationDiff)
        .filter(ConnectReconciliationDiff.id == int(number))
        .with_for_update()
        .first()
    )
