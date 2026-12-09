"""Contrato da API de integração do P+ Connect (`/integrations/v1`), lido dos exemplos que o Connect
publica em `contract/v1/` (cópia em `tests/contract/v1/`, origem em `tests/contract/ORIGEM.md`).

Os nomes são os do JSON (camelCase), como nos outros schemas. Dinheiro é `Decimal` (o Connect manda
texto com 2 casas), data é `date` e data e hora é `datetime` com fuso.

- **Resposta** ignora campo que não conhece (`extra="ignore"`): mudança do `v1` é aditiva. O
  teste do contrato (`tests/test_contract_v1.py`) avisa quando um exemplo traz campo que estes
  modelos ainda não leem, para a decisão de ler ou não ser de propósito.
- **Pedido** recusa campo a mais (`extra="forbid"`), como o Connect (campo desconhecido é 422).
- **Status desconhecido** nunca vira "pagar": quem converte para o espelho trata como não pagar.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ZERO = Decimal("0.00")


class Answer(BaseModel):
    """Resposta do Connect: campo novo é ignorado."""

    # o erro de validação nunca leva o valor recebido (nome, chave) para mensagem ou log
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class Body(BaseModel):
    """Pedido ao Connect: só os campos do contrato."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


# ---- Token (`POST /oauth/token`) ----


class TokenAnswer(Answer):
    access_token: str = Field(repr=False)
    token_type: str = "bearer"
    expires_in: int
    scope: str | None = None


# ---- Erro (`errors/<code>.json`) ----


class ErrorAnswer(Answer):
    """`detail` em pt-BR simples (pode ir para a tela), `code` para o código. Alguns erros trazem a
    lista do que travou (`interviewIds`, `advanceIds`) ou o teto (`netPayable`)."""

    detail: str = ""
    code: str
    requestId: str | None = None
    interviewIds: list[int] = []
    advanceIds: list[int] = []
    netPayable: Decimal | None = None


# Todo `code` que o Connect publica em `contract/v1/errors/`. O teste do contrato falha se aparecer
# um novo: cada código precisa de uma decisão (mensagem na tela, divergência, alerta).
ERROR_CODES = frozenset(
    {
        "already_paid",
        "already_returned",
        "amount_mismatch",
        "covered_by_advance",
        "duplicate_e2e",
        "exceeds_net_payable",
        "idempotency_conflict",
        "insufficient_scope",
        "invalid_client",
        "invalid_request",
        "invalid_scope",
        "invalid_token",
        "mixed_interviewer",
        "not_found",
        "not_payable",
        "not_reversible",
        "rate_limited",
        "returned",
        "unavailable",
        "validation_error",
    }
)


# ---- Projetos e orçamento (`projects:read`) ----


class ClientRef(Answer):
    code: str
    name: str


class ProjectRow(Answer):
    projectId: int
    code: str | None = None
    roc: str | None = None
    title: str
    # active, finished...; desconhecido não muda nada do lado do Financeiro
    status: str | None = None
    valuePerInterview: Decimal | None = None
    paymentTermDays: int | None = None
    budget: Decimal | None = None
    updatedAt: datetime | None = None
    # desde 30/11/2026 (contrato 4.1.1); nulos em projeto antigo
    client: ClientRef | None = None
    startDate: date | None = None
    finishDate: date | None = None


class ProjectsPage(Answer):
    items: list[ProjectRow]
    nextCursor: str | None = None


class PaymentLine(Answer):
    """Linha de pagamento do projeto (contrato 4.1.2): o tipo diz o que a folha paga."""

    lineId: int
    name: str
    # interview, daily, hourly, bonus, advance
    kind: str
    unitValue: Decimal | None = None
    active: bool = True


class TeamMember(Answer):
    """Quem coordena ou supervisiona: o nome só em memória, nunca gravado aqui."""

    name: str = Field(repr=False)
    responsible: bool | None = None


class ProjectTeam(Answer):
    coordinator: TeamMember | None = None
    supervisors: list[TeamMember] = []


class ProjectDetail(ProjectRow):
    """`GET /projects/{id}` (contrato 4.1.2, desde 01/12/2026): o projeto com as linhas de
    pagamento, a plataforma de coleta e a equipe. O Financeiro lê só a equipe, para a Conferência
    do Connect (`HttpConnect.project_team`)."""

    paymentLines: list[PaymentLine] = []
    collectionPlatform: str | None = None
    team: ProjectTeam | None = None


class BudgetItem(Answer):
    itemId: int
    name: str
    kind: str
    amount: Decimal
    expectedPaymentDate: date | None = None
    spent: Decimal = ZERO


class BudgetAnswer(Answer):
    projectId: int
    # nulo = sem limite (ADR 0005)
    budget: Decimal | None = None
    budgetTotal: Decimal | None = None
    launched: Decimal = ZERO
    paid: Decimal = ZERO
    toPay: Decimal = ZERO
    available: Decimal | None = None
    advanced: Decimal = ZERO
    advancePaid: Decimal = ZERO
    advanceToPay: Decimal = ZERO
    items: list[BudgetItem] = []
    updatedAt: datetime | None = None


# ---- Itens a pagar, saldo e adiantamentos (`payables:read`) ----


class PayableRow(Answer):
    interviewId: int
    interviewerId: int
    projectId: int
    # valor cheio da entrevista; sem valor não há o que pagar
    amount: Decimal | None
    launchedOn: date
    dueOn: date | None = None
    # to_pay | covered | paid | removed | returned; desconhecido = não pagar
    status: str
    paidOn: date | None = None
    paymentRef: str | None = None
    updatedAt: datetime
    # interview | daily (diária ou bonificação: dinheiro a pagar, mas não é entrevista)
    kind: str = "interview"
    interviewsDone: int | None = None
    # parte do `amount` que o adiantamento já pagou
    advanceCovered: Decimal = ZERO
    # o que falta pagar desta linha; a baixa soma este valor (contrato 4.2)
    payableAmount: Decimal | None = None


class PayablesPage(Answer):
    items: list[PayableRow]
    nextCursor: str | None = None


class BalanceRow(Answer):
    interviewerId: int
    earned: Decimal
    paid: Decimal
    advancedValue: Decimal = ZERO
    # só entrevistas, nunca negativo
    netPayable: Decimal
    negativeBalance: bool = False
    negativeValue: Decimal = ZERO
    advancePaid: Decimal = ZERO
    advanceToPay: Decimal = ZERO
    # netPayable + advanceToPay: o que ainda sai do Financeiro para a pessoa
    totalToPay: Decimal | None = None


class BalancesAnswer(Answer):
    projectId: int
    items: list[BalanceRow]


class AdvanceRow(Answer):
    advanceId: int
    interviewerId: int
    amount: Decimal
    launchedOn: date
    dueOn: date | None = None
    # to_pay | paid; desconhecido = não pagar
    status: str
    paidOn: date | None = None
    paymentRef: str | None = None
    updatedAt: datetime


class AdvancesAnswer(Answer):
    projectId: int
    items: list[AdvanceRow]


# ---- Entrevistador e situação fiscal (`interviewers:read`) ----


class InterviewerRow(Answer):
    interviewerId: int
    displayName: str = Field(repr=False)
    pixType: str | None = None
    pixKeyMasked: str | None = None
    active: bool = True
    # NF | RPA | nulo (ainda não escolheu)
    fiscalModel: str | None = None


class InterviewersPage(Answer):
    items: list[InterviewerRow]
    nextCursor: str | None = None


class FiscalStatusRow(Answer):
    interviewerId: int
    fiscalModel: str | None = None
    # received | pending | nulo (RPA ou não escolheu)
    invoiceStatus: str | None = None


class FiscalStatusAnswer(Answer):
    items: list[FiscalStatusRow]


# ---- Chave completa e de quem é a chave (`interviewers:pix:read`, `pix:match`) ----


class OnBehalfOf(Body):
    financeUserId: int
    financeUserName: str | None = None


class PaymentDataBody(Body):
    interviewerIds: list[int] = Field(min_length=1, max_length=200)
    purpose: Literal["payment_sheet", "payment_check"]
    projectId: int
    onBehalfOf: OnBehalfOf


class PaymentDataRow(Answer):
    """A chave completa: só em memória, nunca gravada, fora do `repr` para não ir parar em log."""

    interviewerId: int
    name: str = Field(repr=False)
    pixType: str | None = None
    pixKey: str | None = Field(default=None, repr=False)
    pixKeyUpdatedAt: datetime | None = None
    fiscalModel: str | None = None


class PaymentDataAnswer(Answer):
    items: list[PaymentDataRow]


# ---- Folha do projeto (`GET /projects/{id}/payment-sheet` e `POST .../with-pix`, 4.11) ----


class PaymentSheetRow(Answer):
    """Uma linha da folha: uma pessoa, um Pix. O nome só em memória (fora do `repr`)."""

    interviewerId: int
    name: str = Field(repr=False)
    toPay: Decimal
    # False: saldo negativo, sem nada a pagar (não pagar; a linha existe para o aviso)
    payable: bool
    dueOn: date | None = None
    interviews: int = 0
    dailies: int = 0
    bonuses: int = 0
    minutes: int = 0
    firstDay: date | None = None
    lastDay: date | None = None
    days: list[date] = []
    earned: Decimal = ZERO
    paidBefore: Decimal = ZERO
    advanceToPay: Decimal = ZERO
    negativeValue: Decimal = ZERO


class PaymentSheetPixRow(PaymentSheetRow):
    """Com a chave completa: só em memória até montar a planilha, nunca gravada nem logada."""

    pixType: str | None = None
    pixKey: str | None = Field(default=None, repr=False)
    pixKeyUpdatedAt: datetime | None = None


class PaymentSheetTotals(Answer):
    toPay: Decimal
    interviews: int = 0
    dailies: int = 0
    bonuses: int = 0
    minutes: int = 0
    earned: Decimal = ZERO
    paidBefore: Decimal = ZERO
    advanceToPay: Decimal = ZERO
    negativeValue: Decimal = ZERO
    people: int = 0
    payablePeople: int = 0
    negativePeople: int = 0


class PaymentSheetAnswer(Answer):
    projectId: int
    items: list[PaymentSheetRow]
    totals: PaymentSheetTotals


class PaymentSheetPixAnswer(Answer):
    projectId: int
    items: list[PaymentSheetPixRow]
    totals: PaymentSheetTotals


class PaymentSheetBody(Body):
    purpose: Literal["payment_sheet", "payment_check"]
    onBehalfOf: OnBehalfOf
    # sem eles, a folha entrega no máximo 500 chaves (acima disso, 422): peça em partes
    interviewerIds: list[int] | None = Field(default=None, min_length=1, max_length=200)


class KeyRef(Body):
    ref: str = Field(max_length=64)
    pixKey: str = Field(max_length=140, repr=False)


class KeyMatchesBody(Body):
    projectId: int
    keys: list[KeyRef] = Field(min_length=1, max_length=500)


class KeyMatchRow(Answer):
    ref: str
    # nulo = ninguém tem essa chave
    interviewerId: int | None = None
    inProject: bool


class KeyMatchesAnswer(Answer):
    matches: list[KeyMatchRow]


# ---- Baixa e cancelamento (`payments:write`) ----


class ConfirmedBy(Body):
    financeUserId: int
    approvedByFinanceUserId: int | None = None


class PaymentBody(Body):
    """Um Pix, uma pessoa, um projeto. `amount` = soma dos adiantamentos + `payableAmount` das
    entrevistas; ao menos um entre `interviewIds` e `advanceIds`."""

    paymentRef: str = Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")
    e2eId: str
    interviewerId: int
    projectId: int
    amount: Decimal
    paidOn: date
    interviewIds: list[int] = Field(default_factory=list, max_length=500)
    advanceIds: list[int] = Field(default_factory=list, max_length=50)
    confirmedBy: ConfirmedBy


class PaymentAnswer(Answer):
    """Resposta de `POST /payments` (201) e de `GET /payments/{ref}` (200)."""

    paymentRef: str
    # applied | reversed
    status: str = "applied"
    interviewIds: list[int]
    advanceIds: list[int] = []
    amount: Decimal | None = None
    paidOn: date | None = None
    appliedAt: datetime
    reversedAt: datetime | None = None
    # bank_reversal | wrong_match
    reversalReason: str | None = None


class ReversalBody(Body):
    reason: Literal["bank_reversal", "wrong_match"]
    reversedOn: date
    note: str | None = Field(default=None, max_length=255)
    confirmedBy: ConfirmedBy


class ReversalAnswer(Answer):
    paymentRef: str
    status: str = "reversed"
    interviewIds: list[int]
    advanceIds: list[int] = []
    reversedAt: datetime


# ---- Devolução do lançamento (`payables:return`, contrato 4.10) ----


class ReturnedBy(Body):
    financeUserId: int


class ReturnBody(Body):
    returnRef: str = Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")
    projectId: int
    interviewerId: int
    interviewIds: list[int] = Field(min_length=1, max_length=500)
    reason: Literal["wrong_amount", "wrong_person", "duplicate", "missing_document", "other"]
    note: str | None = Field(default=None, max_length=255)
    returnedBy: ReturnedBy


class ReturnAnswer(Answer):
    returnRef: str
    status: str
    interviewIds: list[int]
    returnedAt: datetime


# ---- Eventos (webhook e `GET /events`, `events:read`) ----


class EventEnvelope(Answer):
    """O aviso, sem dado pessoal. Quem recebe relê o recurso na API: não monta estado pelo
    `data`."""

    eventId: str
    seq: int
    type: str
    version: int
    occurredAt: datetime
    data: dict[str, Any]


class EventsPage(Answer):
    items: list[EventEnvelope]
    # o maior `seq` da página; nulo quando nada está visível (mantém o cursor que já tem)
    nextCursor: str | None = None
    # menor `seq` guardado; maior que o cursor = o expurgo de 30 dias apagou eventos não lidos
    oldestAvailableSeq: int | None = None


class InterviewsLaunchedData(Answer):
    projectId: int
    interviewerId: int
    interviewIds: list[int]
    amountTotal: Decimal | None = None
    launchedOn: date | None = None
    # só a diária traz `daily`; sem ele vale `interview`
    kind: str | None = None


class InterviewsChangedData(Answer):
    projectId: int
    interviewIds: list[int]
    # removed | status_changed | returned | amount_changed (reservado)
    change: str


class AdvancesChangedData(Answer):
    projectId: int
    interviewerId: int
    advanceIds: list[int]
    # launched | amount_changed | removed | status_changed
    change: str


class ProjectChangedData(Answer):
    projectId: int
    fields: list[str] = []


class ProjectBudgetChangedData(Answer):
    projectId: int
    oldBudget: Decimal | None = None
    newBudget: Decimal | None = None


class PixChangedData(Answer):
    interviewerId: int
    changedAt: datetime


class FiscalChangedData(Answer):
    interviewerId: int
    # nulo = vale para todos os projetos da pessoa
    projectId: int | None = None


class PaymentEventData(Answer):
    paymentRef: str
    interviewIds: list[int] = []
    advanceIds: list[int] = []


EVENT_DATA: dict[str, type[Answer]] = {
    "interviews.launched": InterviewsLaunchedData,
    "interviews.changed": InterviewsChangedData,
    "advances.changed": AdvancesChangedData,
    "project.changed": ProjectChangedData,
    "project.budget.changed": ProjectBudgetChangedData,
    "interviewer.pix_changed": PixChangedData,
    "interviewer.fiscal_changed": FiscalChangedData,
    "payment.applied": PaymentEventData,
    "payment.reversed": PaymentEventData,
}
