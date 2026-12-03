"""Conferência só de leitura do P+ Connect de verdade (`make conferir-connect`, ADR 0031).

Roda dentro do container da API, com a conta de serviço do `deploy/.env`. Pede um token só com
escopos de leitura e lê projetos, itens a pagar, adiantamentos, saldo, orçamento, situação fiscal e
o feed de eventos, conferindo cada resposta pelos modelos do contrato (`schemas/connect_contract`).

**Não escreve nada.** No Connect: nenhuma baixa, cancelamento, devolução, chave completa
(`payment-data`) ou consulta de chave (`pix-key-matches`). No Financeiro: só lê o banco, para contar
quantos projetos do Connect já existem aqui. **Não mostra dado pessoal:** só contagens, somas por
projeto, números de projeto e situação; nunca nome, chave, título ou valor por pessoa.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import partial

from sqlalchemy.orm import Session

from core.text import format_brl
from models.project_ref import ProjectRef
from models.reference import Company, Project
from schemas.connect_contract import PayableRow, ProjectRow
from services.connect_gateway import ConnectRefused, ConnectUnavailable
from services.connect_http import HttpConnect

# Só leitura: o token não leva `payments:write`, `interviewers:pix:read`, `pix:match` nem
# `payables:return`, então nem por engano esta conferência escreve no Connect.
READ_SCOPES = "projects:read payables:read interviewers:read events:read"
# Projetos em que a conferência lê os itens a pagar, o saldo e o resto (os mais recentes)
SAMPLE_PROJECTS = 2
ZERO = Decimal("0.00")


@dataclass(frozen=True)
class Line:
    ok: bool
    text: str


def _to_pay(row: PayableRow) -> Decimal:
    """O que falta pagar da linha: o `payableAmount` pronto (contrato 4.2)."""
    if row.payableAmount is not None:
        return row.payableAmount
    return (row.amount or ZERO) - row.advanceCovered


def _sample(projects: list[ProjectRow]) -> list[ProjectRow]:
    """Os projetos em andamento mais recentes; sem nenhum em andamento, os mais recentes."""
    active = [p for p in projects if p.status == "active"] or projects
    return sorted(active, key=lambda p: (p.updatedAt is not None, p.updatedAt), reverse=True)[
        :SAMPLE_PROJECTS
    ]


class ProdCheck:
    def __init__(self, connect: HttpConnect, db: Session | None = None) -> None:
        self.connect = connect
        self.db = db
        self.projects: list[ProjectRow] = []
        self.lines: list[Line] = []

    def _step(self, name: str, action: Callable[[], str]) -> bool:
        try:
            self.lines.append(Line(True, f"{name}: {action()}"))
            return True
        except ConnectRefused as exc:
            self.lines.append(Line(False, f"{name}: o Connect recusou ({exc.code})"))
        except ConnectUnavailable as exc:
            why = str(exc) or "fora do ar ou fora do contrato"
            self.lines.append(Line(False, f"{name}: sem resposta válida do Connect ({why})"))
        return False

    def run(self) -> list[Line]:
        if not self._step("token de serviço", self._token):
            return self.lines
        if self._step("projetos", self._projects):
            if self.db is not None:
                self._step("no Financeiro", self._here)
            for project in _sample(self.projects):
                self._step(f"PRJ-{project.projectId}", partial(self._project, project))
        self._step("eventos", self._events)
        return self.lines

    @property
    def failed(self) -> bool:
        return any(not line.ok for line in self.lines)

    def _token(self) -> str:
        scope = self.connect.token_scope()
        return f"escopos {scope}" if scope else "ok"

    def _projects(self) -> str:
        self.projects = self.connect.project_rows()
        status = Counter(p.status or "sem situação" for p in self.projects)
        companies = Counter(p.company for p in self.projects if p.company)
        with_client = sum(p.client is not None for p in self.projects)
        by_status = ", ".join(f"{name} {count}" for name, count in sorted(status.items()))
        by_company = ", ".join(f"{name} {count}" for name, count in sorted(companies.items()))
        return (
            f"{len(self.projects)} ({by_status or 'nenhum'}); com empresa: "
            f"{sum(companies.values())} ({by_company or 'nenhuma'}); com cliente: {with_client}"
        )

    def _here(self) -> str:
        assert self.db is not None
        ids = {p.projectId for p in self.projects}
        linked = {
            pid
            for (pid,) in self.db.query(Project.connect_project_id).filter(
                Project.connect_project_id.in_(ids or {0})
            )
        }
        codes = {str(pid) for pid in ids - linked}
        same_number = {
            code for (code,) in self.db.query(Project.code).filter(Project.code.in_(codes or {""}))
        }
        mapped = sorted(
            code
            for (code,) in self.db.query(Company.connectCompany).filter(
                Company.connectCompany.isnot(None)
            )
        )
        mirror = self.db.query(ProjectRef).count()
        return (
            f"{len(linked)} projetos do Connect já ligados em Cadastros; "
            f"{len(same_number)} números coincidem com projetos daqui sem ligação "
            f"(não são tocados); empresas do Connect ligadas: {', '.join(mapped) or 'nenhuma'}; "
            f"espelho dos comprovantes com {mirror}"
        )

    def _project(self, project: ProjectRow) -> str:
        pid = project.projectId
        # o filtro é do Connect; conferir aqui também deixa a soma certa mesmo se ele mudar
        rows = [r for r in self.connect.payable_rows(pid, status="to_pay") if r.status == "to_pay"]
        kinds = Counter(r.kind for r in rows)
        total = sum((_to_pay(r) for r in rows), ZERO)
        advances = self.connect.project_advances(pid).items
        open_advances = [a for a in advances if a.status == "to_pay"]
        balances = self.connect.project_balances(pid).items
        negative = sum(b.negativeBalance for b in balances)
        budget = self.connect.project_budget(pid)
        limit = "sem limite" if budget.budget is None else format_brl(budget.budget)
        fiscal = self.connect.fiscal_status(pid).items
        pending = sum(f.invoiceStatus == "pending" for f in fiscal)
        return (
            f"{len(rows)} itens a pagar ({kinds.get('interview', 0)} entrevistas, "
            f"{kinds.get('daily', 0)} diárias), {format_brl(total)}; "
            f"{len(open_advances)} adiantamentos a pagar, "
            f"{format_brl(sum((a.amount for a in open_advances), ZERO))}; "
            f"saldo de {len(balances)} pessoas ({negative} com saldo negativo); "
            f"orçamento {limit} com {len(budget.items)} itens; "
            f"situação fiscal de {len(fiscal)} pessoas ({pending} com nota pendente)"
        )

    def _events(self) -> str:
        page = self.connect.events_page(after=0, limit=1)
        oldest = page.oldestAvailableSeq
        first = page.items[0].seq if page.items else None
        if oldest is None and first is None:
            return "feed vazio (nenhum evento guardado)"
        return (
            f"feed respondeu; o mais antigo guardado é o {oldest if oldest is not None else first}"
        )
