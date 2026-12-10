from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, Response

from api.dre import READ_LIMIT, Id, _handle, _xlsx
from api.payables import DbSession, FinanceUser
from core.limiter import limiter
from core.permissions import require_screen
from schemas.project_result import ProjectResultReport
from services import project_result

router = APIRouter(tags=["relatórios"], dependencies=[require_screen("resultado-projeto")])

Result = Annotated[Literal["lucro", "prejuizo"] | None, Query()]


@router.get(
    "/reports/project-result",
    response_model=ProjectResultReport,
    description="Resultado por projeto, por competência: a receita (contas a receber), o custo "
    "(contas a pagar, com a parte do projeto no rateio), o resultado e a margem de cada projeto "
    "com movimento no período. Filtra pela empresa, unidade e cliente do projeto e pelo "
    "resultado (com lucro ou com prejuízo). Não altera nada",
)
@limiter.limit(READ_LIMIT)
def get_project_result(
    request: Request,
    db: DbSession,
    _: FinanceUser,
    start: Annotated[date, Query()],
    end: Annotated[date, Query()],
    company: Id = None,
    unit: Id = None,
    customer: Id = None,
    result: Result = None,
) -> dict[str, Any]:
    return _handle(lambda: project_result.report(db, start, end, company, unit, customer, result))


@router.get(
    "/reports/project-result/export",
    response_class=Response,
    description="O resultado por projeto em Excel (.xlsx), com o período e os filtros na primeira "
    "linha e a linha de total",
)
@limiter.limit(READ_LIMIT)
def export_project_result(
    request: Request,
    db: DbSession,
    _: FinanceUser,
    start: Annotated[date, Query()],
    end: Annotated[date, Query()],
    company: Id = None,
    unit: Id = None,
    customer: Id = None,
    result: Result = None,
) -> Response:
    content = _handle(
        lambda: project_result.export_xlsx(db, start, end, company, unit, customer, result)
    )
    return _xlsx(content, "resultado-por-projeto.xlsx")
