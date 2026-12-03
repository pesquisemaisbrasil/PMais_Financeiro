"""Espelho mínimo do Connect: projetos (`project_refs`) e itens a pagar (`connect_payable_items`).

O Connect é a fonte da verdade. O espelho guarda só ids, valores e datas, sem nome nem chave.
Um dado mais velho que o já gravado é ignorado (`connectUpdatedAt`), para que evento ou leitura
fora de ordem não desfaça o que já se sabe.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.connect_payable_item import ConnectPayableItem
from models.project_ref import ProjectRef
from models.receipt import ReceiptAllocation
from models.reference import Company, Project
from services.connect_gateway import (
    ConnectAdvance,
    ConnectGateway,
    ConnectPayable,
    ConnectProject,
)

# `covered`: o adiantamento já pagou a entrevista inteira; nunca é oferecida para pagar.
# Status que o Financeiro não conhece vira cancelado: não paga (regra de versão do v1).
STATUS = {"to_pay": "a_pagar", "covered": "adiantamento", "paid": "pago", "removed": "cancelado"}
# o adiantamento: a pagar ou pago; desconhecido = não pagar
ADVANCE_STATUS = {"to_pay": "a_pagar", "paid": "pago"}


class SyncConflict(Exception):
    """Outra sincronização gravou o mesmo projeto no mesmo instante. Nada desta foi gravado."""


# A situação do projeto do Connect no projeto de Cadastros; outra situação do Connect não muda nada.
SITUATION = {"active": "em_andamento", "finished": "encerrado"}

# Margem da busca periódica: um projeto gravado fora de ordem no Connect, com `updatedAt` um pouco
# menor que o último visto, não se perde (o mesmo cuidado do guia para `/payables`).
SINCE_MARGIN = timedelta(minutes=5)


@dataclass
class ProjectSync:
    """O que uma sincronização dos projetos fez, para a tela e o log (só números)."""

    read: int = 0  # projetos que o Connect devolveu nesta leitura
    created: int = 0  # entraram em Cadastros agora
    updated: int = 0  # já estavam ligados; o título acompanhou o Connect
    without_company: int = 0  # o projeto do Connect ainda não tem empresa
    unmapped: int = 0  # a empresa do Connect não está ligada a nenhuma empresa daqui
    clashes: int = 0  # já existe aqui um projeto com o mesmo número, sem ligação: não é tocado
    mirror: int = 0  # projetos no espelho dos comprovantes


def _financial_project(
    db: Session, project: ConnectProject, companies: dict[str, int], result: ProjectSync
) -> None:
    """O projeto do Connect em Cadastros, na empresa daqui ligada ao `company` dele (ADR 0031).

    Só mexe no projeto que o próprio Connect criou aqui (`connect_project_id`). Um projeto daqui
    com o mesmo número na mesma empresa, sem ligação (importado do sistema antigo ou cadastrado à
    mão), não é tocado: conta como "coincide" para alguém ligar à mão."""
    if not project.company:
        result.without_company += 1
        return
    company_id = companies.get(project.company)
    if company_id is None:
        result.unmapped += 1
        return
    situation = SITUATION.get(project.status or "")
    # sem espaço nas pontas, como o cadastro guarda (revisão de 02/12)
    title = project.title.strip()[:200].strip()
    linked = db.query(Project).filter_by(connect_project_id=project.id).first()
    if linked is not None:
        # O que vem do Connect acompanha o Connect (nome e situação); o que o financeiro completou
        # aqui (cliente, unidade, centro de custo, tipo, incentivo) não muda. A empresa fica a da
        # criação: trocar a de um projeto com lançamento aqui é decisão do financeiro.
        changed = linked.title != title
        linked.title = title
        if situation and linked.status != situation:
            linked.status = situation
            changed = True
        result.updated += changed
        return
    code = str(project.id)
    # o número já existe aqui nessa empresa, ou num projeto sem empresa (que o segura em todas)
    clash = (
        db.query(Project.id)
        .filter(
            Project.code == code,
            or_(Project.company_id == company_id, Project.company_id.is_(None)),
        )
        .first()
    )
    if clash is not None:
        result.clashes += 1
        return
    db.add(
        Project(
            code=code,
            title=title,
            company_id=company_id,
            connect_project_id=project.id,
            status=situation or "em_andamento",
        )
    )
    result.created += 1


def _since(db: Session) -> datetime | None:
    """De onde a busca periódica continua: o maior `updatedAt` já visto, menos a margem."""
    last = db.query(func.max(ProjectRef.connectUpdatedAt)).scalar()
    return _as_utc(last) - SINCE_MARGIN if last else None


def sync_projects(
    db: Session, connect: ConnectGateway, *, incremental: bool = False
) -> ProjectSync:
    """Traz os projetos do Connect: o espelho dos comprovantes (`project_refs`) e, para o projeto
    com empresa ligada aqui, o projeto de Cadastros (fase 6 da integração, parte 1, ADR 0031).

    `incremental=True` (a busca periódica) pede só o que mudou desde a última leitura: a criação
    de projeto no Connect não gera evento para o Financeiro, então é assim que ele aparece aqui. A
    chamada HTTP vem antes de qualquer gravação."""
    since = _since(db) if incremental else None
    projects = connect.list_projects(updated_since=since)
    result = ProjectSync(read=len(projects))
    now = datetime.now(UTC)
    companies = {
        code: company_id
        for code, company_id in db.query(Company.connectCompany, Company.id).filter(
            Company.connectCompany.isnot(None)
        )
    }
    for project in projects:
        ref = db.query(ProjectRef).filter_by(connect_project_id=project.id).first()
        if ref is None:
            ref = ProjectRef(connect_project_id=project.id)
            db.add(ref)
        ref.title = project.title.strip()[:255]
        ref.paymentTermDays = project.payment_term_days
        # o resto do que o Connect manda, só para mostrar (no Financeiro não se edita)
        ref.code = (project.code or "")[:30] or None
        ref.roc = (project.roc or "")[:30] or None
        ref.status = (project.status or "")[:20] or None
        # cortados no tamanho da coluna: um valor maior que o do contrato não pode parar a busca
        ref.company = (project.company or "")[:20] or None
        ref.clientCode = (project.client_code or "")[:10] or None
        ref.clientName = (project.client_name or "")[:120] or None
        ref.startDate = project.start_date
        ref.finishDate = project.finish_date
        ref.valuePerInterview = project.value_per_interview
        ref.budget = project.budget
        if project.updated_at is not None:
            ref.connectUpdatedAt = project.updated_at
        ref.syncedAt = now
        _financial_project(db, project, companies, result)
    try:
        db.commit()
    except IntegrityError as exc:
        # a busca periódica e o botão criaram o mesmo projeto ao mesmo tempo: a próxima acerta
        db.rollback()
        raise SyncConflict from exc
    result.mirror = db.query(ProjectRef).count()
    return result


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _upsert(
    db: Session,
    row: ConnectPayableItem | None,
    make: Callable[[], ConnectPayableItem],
    status: str,
    updated_at: datetime,
    **values: Any,
) -> None:
    """Grava no espelho o que o Connect disse, sem desfazer o que já se sabe de mais novo."""
    if row is not None and _as_utc(row.connectUpdatedAt) > updated_at:
        return  # já temos coisa mais nova
    if row is None:
        row = make()
        db.add(row)
    elif row.status == "pago" and status == "a_pagar":
        # o Financeiro já aplicou a baixa; o Connect ainda não refletiu. Só a data avança, para a
        # mesma leitura não voltar a cada rodada
        row.connectUpdatedAt = updated_at
        return
    for name, value in values.items():
        setattr(row, name, value)
    row.status = status
    row.connectUpdatedAt = updated_at
    row.syncedAt = datetime.now(UTC)


def apply_item(db: Session, project: ProjectRef, payable: ConnectPayable) -> None:
    """Grava no espelho uma entrevista lida do Connect."""
    _upsert(
        db,
        db.query(ConnectPayableItem).filter_by(connect_interview_id=payable.interview_id).first(),
        lambda: ConnectPayableItem(
            kind="entrevista", connect_interview_id=payable.interview_id, project_ref_id=project.id
        ),
        STATUS.get(payable.status, "cancelado"),
        _as_utc(payable.updated_at),
        connect_interviewer_id=payable.interviewer_id,
        # sem a parte que o adiantamento já pagou: a conciliação e a baixa somam este valor
        amount=payable.net_amount,
        launchedAt=payable.launched_at,
        dueOn=payable.due_on,
        paidOn=payable.paid_on,
    )


def apply_advance(db: Session, project: ProjectRef, advance: ConnectAdvance) -> None:
    """Grava no espelho um adiantamento lido do Connect (fase 1, Q63): ele entra na mesma fila
    das entrevistas e é pago pela mesma baixa."""
    _upsert(
        db,
        db.query(ConnectPayableItem).filter_by(connect_advance_id=advance.advance_id).first(),
        lambda: ConnectPayableItem(
            kind="adiantamento", connect_advance_id=advance.advance_id, project_ref_id=project.id
        ),
        ADVANCE_STATUS.get(advance.status, "cancelado"),
        _as_utc(advance.updated_at),
        connect_interviewer_id=advance.interviewer_id,
        amount=advance.amount,
        launchedAt=advance.launched_at,
        dueOn=advance.due_on,
        paidOn=advance.paid_on,
    )


def retire_missing_advances(
    db: Session, project: ProjectRef, seen: set[int], people: set[int] | None = None
) -> None:
    """O adiantamento apagado no Connect some de `/advances`, que vem inteiro, sem paginação. O
    que estava a pagar aqui, sem Pix reservado, deixa de ser pago. `people` limita às pessoas que
    a leitura cobriu."""
    query = db.query(ConnectPayableItem).filter(
        ConnectPayableItem.project_ref_id == project.id,
        ConnectPayableItem.kind == "adiantamento",
        ConnectPayableItem.status == "a_pagar",
        ConnectPayableItem.connect_advance_id.notin_(seen),
        ~exists().where(ReceiptAllocation.payable_item_id == ConnectPayableItem.id),
    )
    if people is not None:
        query = query.filter(ConnectPayableItem.connect_interviewer_id.in_(people))
    for row in query:
        row.status = "cancelado"
        row.syncedAt = datetime.now(UTC)
    db.flush()  # a conta da folha é refeita logo depois, a partir do espelho


def sync_items(
    db: Session, connect: ConnectGateway, project: ProjectRef, interviewer_ids: set[int]
) -> int:
    """Relê no Connect os itens das pessoas e atualiza o espelho. Chamada HTTP e gravação ficam
    separadas: primeiro lê tudo, depois grava de uma vez."""
    if not interviewer_ids:
        return 0
    payables = connect.list_payables(project.connect_project_id, sorted(interviewer_ids))
    advances = [
        a
        for a in connect.list_advances(project.connect_project_id)
        if a.interviewer_id in interviewer_ids
    ]
    for payable in payables:
        apply_item(db, project, payable)
    for advance in advances:
        apply_advance(db, project, advance)
    db.flush()
    retire_missing_advances(db, project, {a.advance_id for a in advances}, interviewer_ids)
    db.commit()
    return len(payables) + len(advances)
