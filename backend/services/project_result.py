"""Resultado por projeto (Bruno, 10/12/2026): receita, custo, resultado e margem de cada projeto.

Só lê, com a regra do DRE (por competência):
- Receita: as contas a receber do projeto, sem as canceladas e as excluídas.
- Custo: as contas a pagar, sem as provisões, canceladas, substituídas e excluídas; a conta
  repartida entre projetos entra em cada um com a parte dele no rateio.
- Competência: a do título; a conta a pagar sem competência usa o mês da emissão.
- Valor: o líquido, com acréscimos, descontos e impostos, o mesmo das listas e do Relatório do
  projeto (Q39; Bruno, 10/12). A parte de cada projeto no rateio é a do Relatório do projeto.
- Fora do resultado: a conta que o DRE deixa fora (ativo, adiantamento, empréstimo, aporte), pela
  linha do DRE da conta ou, sem ela, do grupo, não entra na receita nem no custo.
- Margem: o resultado sobre a receita; sem receita, fica em branco.
- Só aparecem os projetos com receita ou custo no período. Os filtros (empresa, unidade e cliente)
  são os do cadastro do projeto, e quem vê só algumas empresas vê só os projetos delas (ADR 0029).
  O planejado espera o orçamento do Connect (Q40).
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from core import company_scope
from core.text import format_date_br
from core.xlsx import Percent, build_xlsx
from models.payable import Payable
from models.receivable import Receivable
from models.reference import (
    BusinessUnit,
    Company,
    Customer,
    ExpenseCategory,
    ExpenseCategoryGroup,
    Project,
)
from services import payable as payables
from services import receivable as receivables
from services.dre import OUTSIDE, ZERO, Filters, filter_names, month_bounds, months
from services.payable import PayableInvalid

RESULTS = {"lucro": "com lucro", "prejuizo": "com prejuízo"}
PLACES = Decimal("0.0001")


def _margin(result: Decimal, revenue: Decimal) -> Decimal | None:
    return (result / revenue).quantize(PLACES) if revenue > 0 else None


def _outside() -> Any:
    """As contas fora do resultado do DRE: pela linha da conta ou, sem ela, pela do grupo."""
    return (
        select(ExpenseCategory.id)
        .outerjoin(ExpenseCategoryGroup, ExpenseCategory.group_id == ExpenseCategoryGroup.id)
        .where(func.coalesce(ExpenseCategory.dreLine, ExpenseCategoryGroup.dreLine) == OUTSIDE)
    )


def _amounts(db: Session, start: date, end: date) -> dict[int, dict[str, Decimal]]:
    """Por projeto, a receita e o custo do período."""
    wanted = months(start, end)
    first, after = month_bounds(wanted)
    totals: dict[int, dict[str, Decimal]] = defaultdict(lambda: {"revenue": ZERO, "cost": ZERO})
    incoming = (
        db.query(Receivable)
        .options(selectinload(Receivable.adjustments))
        .filter(
            Receivable.deletedAt.is_(None),
            Receivable.canceledAt.is_(None),
            Receivable.project_id.isnot(None),
            Receivable.competence.in_(wanted),
            Receivable.category_id.not_in(_outside()),
        )
    )
    for title in incoming:
        totals[title.project_id]["revenue"] += receivables.net_amount(title)
    outgoing = (
        db.query(Payable)
        .options(selectinload(Payable.allocations), selectinload(Payable.adjustments))
        .filter(
            Payable.allocations.any(),
            Payable.deletedAt.is_(None),
            Payable.canceledAt.is_(None),
            Payable.replaced_by_id.is_(None),
            Payable.type == "real",
            Payable.category_id.not_in(_outside()),
            or_(
                Payable.competence.in_(wanted),
                and_(
                    Payable.competence.is_(None),
                    Payable.issueDate >= first,
                    Payable.issueDate < after,
                ),
            ),
        )
    )
    for title in outgoing:
        for project_id, share in payables.allocation_shares(
            payables.net_amount(title), title
        ).items():
            totals[project_id]["cost"] += share
    return totals


def report(
    db: Session,
    start: date,
    end: date,
    company: int | None = None,
    unit: int | None = None,
    customer: int | None = None,
    result: str | None = None,
) -> dict[str, Any]:
    totals = _amounts(db, start, end)
    query = company_scope.visible_projects(db, db.query(Project)).filter(
        Project.id.in_(list(totals) or [0])
    )
    for field, value in (
        (Project.company_id, company),
        (Project.unit_id, unit),
        (Project.customer_id, customer),
    ):
        if value is not None:
            query = query.filter(field == value)
    projects = query.all()
    companies = {c.id: c.label for c in db.query(Company)}
    units = {u.id: u.name for u in db.query(BusinessUnit)}
    customer_ids = {p.customer_id for p in projects if p.customer_id is not None}
    customers = {
        c.id: c.nickname for c in db.query(Customer).filter(Customer.id.in_(customer_ids or [0]))
    }

    rows = []
    for project in projects:
        revenue, cost = totals[project.id]["revenue"], totals[project.id]["cost"]
        net = revenue - cost
        if (result == "lucro" and net <= 0) or (result == "prejuizo" and net >= 0):
            continue
        rows.append(
            {
                "projectId": project.id,
                "code": project.code,
                "title": project.title,
                "company": companies.get(project.company_id),
                "unit": units.get(project.unit_id),
                "customer": customers.get(project.customer_id),
                "status": project.status,
                "revenue": revenue,
                "cost": cost,
                "result": net,
                "margin": _margin(net, revenue),
            }
        )
    # o código do projeto é número em texto: "999" vem antes de "1804"
    rows.sort(key=lambda row: (len(row["code"]), row["code"], row["company"] or ""))
    revenue = sum((row["revenue"] for row in rows), ZERO)
    cost = sum((row["cost"] for row in rows), ZERO)
    return {
        "rows": rows,
        "total": {
            "revenue": revenue,
            "cost": cost,
            "result": revenue - cost,
            "margin": _margin(revenue - cost, revenue),
        },
    }


def export_xlsx(
    db: Session,
    start: date,
    end: date,
    company: int | None = None,
    unit: int | None = None,
    customer: int | None = None,
    result: str | None = None,
) -> bytes:
    names = filter_names(db, Filters(company=company, unit=unit))
    if customer is not None:
        record = db.get(Customer, customer)
        if record is None:
            raise PayableInvalid("O filtro de cliente não existe mais. Limpe e escolha de novo")
        names.append(f"cliente={record.nickname}")
    if result is not None:
        names.append(f"resultado={RESULTS[result]}")
    data = report(db, start, end, company, unit, customer, result)
    headers = [
        "Projeto",
        "Empresa",
        "Unidade",
        "Cliente",
        "Receita",
        "Custo",
        "Resultado",
        "Margem",
    ]
    rows = [
        [
            f"PRJ-{row['code']} · {row['title']}",
            row["company"] or "",
            row["unit"] or "",
            row["customer"] or "",
            row["revenue"],
            row["cost"],
            row["result"],
            Percent(row["margin"]) if row["margin"] is not None else None,
        ]
        for row in data["rows"]
    ]
    title = (
        f"Resultado por projeto, por competência · {format_date_br(start)} a "
        f"{format_date_br(end)} · "
        + ("filtros: " + ", ".join(names) if names else "filtros: nenhum")
    )
    margin = data["total"]["margin"]
    return build_xlsx(
        sheet="Resultado",
        title=title,
        headers=headers,
        rows=rows,
        total_columns=range(4, 7),
        # a margem do total não é soma: é a do total, como na tela
        total_values={7: Percent(margin) if margin is not None else None},
    )
