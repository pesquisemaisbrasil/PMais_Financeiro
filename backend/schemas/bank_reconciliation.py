from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class SuggestionOut(BaseModel):
    """Um lançamento (e a pessoa dele, quando tem itens) que pode ser a origem da linha."""

    targetKind: Literal["payable", "receivable"]
    targetId: int
    itemId: int | None
    description: str
    who: str | None
    projectCodes: list[str]
    amount: Decimal
    # o dia da baixa que bateu com a linha
    paidOn: date
    score: int
    reasons: list[str]
    # o que o lançamento já diz, para a tela preencher (a pessoa confere e muda)
    classification: str | None
    nfNumber: str | None
    nfIssuedOn: date | None


class StrongSuggestionOut(BaseModel):
    """Uma linha pendente com a sugestão segura, para conferir antes de aceitar em lote."""

    transactionId: int
    postedOn: date
    description: str
    amount: Decimal
    suggestion: SuggestionOut


class AcceptItem(BaseModel):
    transactionId: int
    targetKind: Literal["payable", "receivable"]
    targetId: int
    itemId: int | None = None


class AcceptIn(BaseModel):
    """As sugestões que a pessoa conferiu, com o mesmo período da lista."""

    start: date | None = None
    end: date | None = None
    items: list[AcceptItem] = Field(min_length=1, max_length=200)


class AcceptOut(BaseModel):
    accepted: int


class ReconcileIn(BaseModel):
    targetKind: Literal["payable", "receivable"]
    targetId: int
    itemId: int | None = None
    classification: str = Field(default="", max_length=20)
    nfNumber: str | None = Field(default=None, max_length=50)
    nfIssuedOn: date | None = None


class ExceptionIn(BaseModel):
    reason: str = Field(default="", max_length=300)
    classification: str | None = Field(default=None, max_length=20)


class UndoIn(BaseModel):
    reason: str = Field(default="", max_length=300)


class ReconciliationOut(BaseModel):
    kind: Literal["lancamento", "excecao"]
    classification: str | None
    classificationLabel: str | None
    # o que a linha está ligada a: o lançamento (e a pessoa), ou o motivo da exceção
    label: str
    targetKind: Literal["payable", "receivable"] | None
    targetId: int | None
    nfNumber: str | None
    nfIssuedOn: date | None
    by: str | None
    at: datetime
