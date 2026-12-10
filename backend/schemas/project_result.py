from decimal import Decimal

from pydantic import BaseModel


class ProjectResultTotal(BaseModel):
    revenue: Decimal
    cost: Decimal
    result: Decimal
    # o resultado sobre a receita (0,125 = 12,5%); sem receita, vazio
    margin: Decimal | None


class ProjectResultRow(ProjectResultTotal):
    """Um projeto com receita ou custo no período."""

    projectId: int
    code: str
    title: str
    company: str | None
    unit: str | None
    customer: str | None
    status: str


class ProjectResultReport(BaseModel):
    rows: list[ProjectResultRow]
    total: ProjectResultTotal
