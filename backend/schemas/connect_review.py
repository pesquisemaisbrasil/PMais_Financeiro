"""Conferência do Connect: os lançamentos da folha esperando aprovação.

O serviço é o `services/connect_review.py`.

Os nomes das pessoas e da supervisão vêm do Connect na hora e só passam pela resposta: nunca são
gravados aqui.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field

Situation = Literal["nova", "mudou"]


class ReviewSummary(BaseModel):
    connectProjectId: int
    dueOn: date
    projectId: int
    projectCode: str
    projectTitle: str
    companyName: str | None
    # a descrição da conta em Contas a pagar ("Entrevistadores do Connect · 1810 ...")
    description: str
    people: int
    interviews: int
    advances: int
    # o lançamento inteiro, e a parte que espera aprovação (o resto já está na conta)
    amount: Decimal
    pendingAmount: Decimal
    pendingItems: int
    situation: Situation
    firstLaunchedOn: date
    lastChangeAt: datetime
    # a conta "Do Connect" deste vencimento, se já existe
    payableId: int | None
    # por que a aprovação não chegaria à conta (baixa feita, mês fechado); None = pode aprovar
    blocked: str | None


class ReviewList(BaseModel):
    # False: a folha do Connect não está ligada (sem a data do primeiro lançamento)
    ready: bool
    items: list[ReviewSummary]


class ReviewPerson(BaseModel):
    interviewerId: int
    # None: o Connect não respondeu, ou não conhece mais a pessoa
    name: str | None
    interviews: int
    interviewsAmount: Decimal
    advanceAmount: Decimal
    amount: Decimal
    # NF, RPA ou Sem NF; None quando o Connect não respondeu
    document: str | None
    invoice: str | None
    situation: Literal["nova", "mudou", "aprovada"]


class SupervisorOut(BaseModel):
    name: str
    responsible: bool


class SupervisionOut(BaseModel):
    coordinator: str | None
    supervisors: list[SupervisorOut]


class AccountOut(BaseModel):
    """Como o lançamento entra (ou já está) em Contas a pagar."""

    description: str
    # None: o plano de contas ou a forma da folha não estão cadastrados (a folha fica parada)
    category: str | None
    paymentMethod: str | None
    unit: str | None
    costCenter: str | None
    competence: str  # AAAA-MM


class ReviewDetail(ReviewSummary):
    fingerprint: str
    account: AccountOut
    # adiantamentos deste vencimento retidos (Q79): não entram na conta nem com a aprovação
    heldAdvances: int
    peopleLines: list[ReviewPerson]
    connectAvailable: bool
    teamAvailable: bool  # a equipe do projeto chegou do Connect (só para saber com quem falar)
    supervision: SupervisionOut | None


class ApproveIn(BaseModel):
    # a impressão digital do detalhe que a pessoa conferiu
    fingerprint: Annotated[str, Field(min_length=8, max_length=64)]


class ApproveOut(BaseModel):
    payableId: int
    amount: Decimal
    people: int
    dueOn: date
