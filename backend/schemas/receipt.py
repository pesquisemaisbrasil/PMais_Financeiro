from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field

Group = Literal[
    "no_projeto", "fora_do_projeto", "chave_nao_cadastrada", "erro_leitura", "duplicado"
]
ReconcileStatus = Literal["bate", "pago_a_mais", "nao_fecha"]


class BatchCreate(BaseModel):
    parts: Annotated[int, Field(ge=1, le=10000)]
    # lançamento de Contas a pagar de onde o PDF é enviado
    payableId: int | None = None


class DiscardIn(BaseModel):
    discarded: bool


class BatchProgress(BaseModel):
    id: int
    status: Literal["enviando", "pronto", "confirmado"]
    partsExpected: int
    partsReceived: int
    receiptsTotal: int
    createdAt: datetime
    confirmedAt: datetime | None


class BatchSummary(BatchProgress):
    outOfProjectCount: int
    paidTotal: Decimal


class PartResult(BaseModel):
    partIndex: int
    pageOffset: int
    receiptsCount: int
    error: str | None


class PartError(BaseModel):
    partIndex: int
    error: str | None


class ReceiptItem(BaseModel):
    id: int
    page: int
    group: Group
    # desfeito / devolvido: a baixa foi desfeita pelo Connect (fase 4); no devolvido, o banco
    # devolveu o Pix, e o mesmo ID não paga de novo
    status: Literal["pendente", "pago", "descartado", "desfeito", "devolvido"]
    # só quando a chave não casa com ninguém
    name: str | None
    interviewerId: int | None
    keyMasked: str | None
    amount: Decimal | None
    paidOn: date | None
    error: str | None
    reconcileStatus: ReconcileStatus | None
    itemsToPay: int
    message: str | None
    # só depois de confirmar
    payment: Literal["aguardando_connect", "aplicada", "recusada", "desfeita"] | None = None
    paymentMessage: str | None = None


class BalanceOut(BaseModel):
    """O saldo da pessoa no Connect (`/balances`, fase 1, Q63): só ids e valores, e o nome que a
    tela já mostra. `negativeValue` é o adiantamento que passou do que ela fez."""

    interviewerId: int
    name: str | None
    earned: Decimal
    paid: Decimal
    advanced: Decimal
    netPayable: Decimal
    advanceToPay: Decimal
    totalToPay: Decimal
    negativeValue: Decimal


class BatchDetail(BatchProgress):
    receipts: list[ReceiptItem]
    partErrors: list[PartError]
    # None: o Connect não respondeu agora (a tela diz que o saldo não está disponível)
    balances: list[BalanceOut] | None = None


class ConfirmIn(BaseModel):
    # código do autenticador de quem confirma; obrigatório para quem tem MFA cadastrado
    code: str | None = None
    # só quando o PDF veio de um lançamento: de onde saiu o dinheiro e como
    bankAccountId: int | None = None
    paymentMethodId: int | None = None


class PaymentSheetIn(BaseModel):
    # código do autenticador de quem baixa; obrigatório para quem tem MFA cadastrado
    code: str | None = None


class ConfirmResult(BaseModel):
    paidReceipts: int
    paidItems: int
    paidTotal: Decimal
    awaitingConnect: int
    refused: int


class DivergenceItem(BaseModel):
    # baixa (o Connect recusou o pedido) | conferencia (diferença da conferência diária, fase 2)
    kind: Literal["baixa", "conferencia"]
    # na baixa, o `paymentRef`; na conferência, `conferencia-<id>`
    paymentRef: str
    projectId: int
    projectTitle: str
    # só na baixa: de que envio e de que página do PDF veio o Pix
    batchId: int | None
    receiptId: int | None
    page: int | None
    keyMasked: str | None
    amount: Decimal | None
    paidOn: date | None
    code: str | None
    message: str
    # marcada como resolvida: quando, por quem e o que foi feito
    resolvedAt: datetime | None
    resolvedBy: str | None
    resolutionNote: str | None


class ResolveDivergenceIn(BaseModel):
    note: str = Field(default="", max_length=500)


class ReversalIn(BaseModel):
    """Desfazer baixa pelo Connect (fase 4). `reversedOn` só no Pix devolvido pelo banco; a nota
    vai ao Connect e é conferida (sem CPF nem chave Pix) no serviço."""

    reason: Literal["bank_reversal", "wrong_match"]
    reversedOn: date | None = None
    note: str = Field(default="", max_length=500)
    code: str | None = Field(default=None, max_length=20)


class ReversalOut(BaseModel):
    # aplicada (desfeita no Connect e aqui), recusada, pendente_envio/enviada (esperando o
    # Connect) ou periodo_fechado (desfeita lá; aqui o estorno espera o mês reabrir)
    status: Literal["aplicada", "recusada", "pendente_envio", "enviada", "periodo_fechado"]
    message: str


class ProjectOut(BaseModel):
    id: int
    connectProjectId: int
    title: str


class ProjectSyncOut(BaseModel):
    """O que "Atualizar do Connect" fez em Cadastros → Projetos (ADR 0031). Só números."""

    read: int
    created: int
    updated: int
    clashes: int
    mirror: int


class NotificationOut(BaseModel):
    id: int
    type: str
    title: str
    body: str | None
    link: str | None
    readAt: datetime | None
    createdAt: datetime
