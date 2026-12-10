from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from schemas.adjustment import AdjustmentIn, AdjustmentOut
from schemas.tax_rates import TaxRateOut

Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
OptionalMoney = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
PeriodMode = Literal["dia", "semana", "mes", "ano", "tudo", "periodo"]
Indicator = Literal[
    "total", "pagos", "pendentes", "vencidos", "hoje", "avencer", "provisoes", "cancelados"
]
Tab = Literal["todas", "agrupados", "provisoes", "connect", "relatorio"]
SortColumn = Literal[
    "vencimento",
    "fornecedor",
    "documento",
    "projeto",
    "categoria",
    "centro",
    "forma",
    "empresa",
    "situacao",
    "valor",
    "pago",
    "pendente",
]
DocumentType = Literal["Sem documento", "NF", "Boleto", "Fatura", "Recibo", "Contrato"]
DateField = Literal["vencimento", "competencia", "baixa"]
SituationFilter = Literal[
    "pago", "parcial", "vencido", "hoje", "a_vencer", "devolvido", "cancelado", "substituido"
]
KindFilter = Literal["real", "provisao"]
RecurrenceKind = Literal["mensal", "semanal", "parcelado"]


class AllocationIn(BaseModel):
    projectId: int
    amount: Money


class PayableCreate(BaseModel):
    type: KindFilter = "real"
    issueDate: date
    dueDate: date
    amount: Money
    # Provisão pode ainda não ter fornecedor; a conta real, sempre tem.
    supplierId: int | None = None
    categoryId: int
    companyId: int
    unitId: int
    costCenterId: int
    paymentMethodId: int
    description: ShortText
    allocations: list[AllocationIn] = Field(default=[], max_length=200)
    documentType: DocumentType = "Sem documento"
    documentNumber: str | None = Field(default=None, max_length=50)
    documentDate: date | None = None
    barcode: str | None = Field(default=None, max_length=60)
    competence: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    docsReceivedOn: date | None = None
    isTransfer: bool = False
    notes: str | None = Field(default=None, max_length=2000)
    adjustments: list[AdjustmentIn] = Field(default=[], max_length=60)


class ProvisionReplace(BaseModel):
    # Ou liga a uma conta já lançada, ou lança o real agora, com o valor e o fornecedor.
    realId: int | None = None
    supplierId: int | None = None
    amount: Money | None = None


class ReplacementCandidate(BaseModel):
    id: int
    description: str
    payee: str
    amount: Decimal


class BatchReclassify(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    projectId: int | None = None
    categoryId: int | None = None
    costCenterId: int | None = None
    # Como no sistema antigo (Camila, 16/11): o mesmo vencimento e o mesmo valor em todas.
    dueDate: date | None = None
    amount: Money | None = None


class BatchEditRow(BaseModel):
    """Uma linha da edição em lote, conta por conta (18/11), como na tela "Edição em Lote"."""

    id: int
    description: ShortText
    amount: Money
    dueDate: date
    # Como na edição da conta: o que não vier não muda; null limpa.
    supplierId: int | None = None
    payOn: date | None = None
    competence: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    notes: str | None = Field(default=None, max_length=2000)


class BatchEdit(BaseModel):
    # Só as linhas marcadas na tela: as outras nem vêm
    rows: list[BatchEditRow] = Field(min_length=1, max_length=500)


class PayableUpdate(BaseModel):
    description: ShortText
    amount: Money
    dueDate: date
    # Os campos abaixo são opcionais: o que não vier não muda. Para limpar um texto ou uma data,
    # mande o campo com null. A empresa vem da unidade.
    supplierId: int | None = None
    unitId: int | None = None
    categoryId: int | None = None
    costCenterId: int | None = None
    paymentMethodId: int | None = None
    documentType: DocumentType | None = None
    documentNumber: str | None = Field(default=None, max_length=50)
    documentDate: date | None = None
    barcode: str | None = Field(default=None, max_length=60)
    competence: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    docsReceivedOn: date | None = None
    payOn: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    isTransfer: bool | None = None
    # Não vindo, não muda; vindo, troca a lista inteira (vazia tira todos).
    adjustments: list[AdjustmentIn] | None = Field(default=None, max_length=60)
    # O projeto ou o rateio (testes de 16/11: "se eu precisar editar, preciso que edite tudo").
    # Não vindo, não muda; vindo, troca a divisão inteira, que precisa somar o valor.
    allocations: list[AllocationIn] | None = Field(default=None, min_length=1, max_length=200)


class PaymentCreate(BaseModel):
    paidOn: date
    amount: Money
    bankAccountId: int
    paymentMethodId: int
    surcharge: OptionalMoney = Decimal("0")
    discount: OptionalMoney = Decimal("0")
    transactionId: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None
    ) = None
    note: str | None = Field(default=None, max_length=500)


class BatchPaymentCreate(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    paidOn: date
    bankAccountId: int
    paymentMethodId: int
    note: str | None = Field(default=None, max_length=500)


class BatchIds(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class BatchPaymentResult(BaseModel):
    total: Decimal
    count: int


class BatchCount(BaseModel):
    count: int


class BatchDeleteResult(BaseModel):
    count: int


class BatchAttachResult(BaseModel):
    # contas que receberam o documento, e as que já tinham o mesmo arquivo
    count: int
    skipped: int


class ReasonIn(BaseModel):
    reason: Reason


class PaymentReverse(BaseModel):
    kind: Literal["estorno", "devolucao"]
    reason: Reason
    # Devolução: dia em que o dinheiro voltou. Estorno é sempre hoje.
    on: date | None = None


class PaymentBatchReverse(BaseModel):
    """Estorno de várias baixas de uma conta de uma vez, todas ou nenhuma, com a data de hoje
    (Bruno, 27/11/2026)."""

    paymentIds: list[int] = Field(min_length=1, max_length=5000)
    reason: Reason


class AllocationOut(BaseModel):
    projectId: int
    code: str
    amount: Decimal
    # a parte do projeto no líquido da conta (reunião de 04/12/2026); vazio fora da lista
    share: Decimal | None = None


class ProjectPart(BaseModel):
    """Conta com rateio na lista procurada por projeto: a parte dos projetos procurados
    (reunião de 04/12/2026). Os outros campos da linha continuam com a conta inteira."""

    projectIds: list[int]
    amount: Decimal
    paid: Decimal
    pending: Decimal


class SeriesInfo(BaseModel):
    id: int
    index: int
    count: int
    kind: RecurrenceKind
    estimated: bool


class PayableRow(BaseModel):
    id: int
    type: str
    origin: str
    situation: str
    dueDate: date
    payee: str
    description: str
    documentType: str
    documentNumber: str | None
    allocations: list[AllocationOut]
    categoryName: str
    costCenterName: str
    paymentMethodName: str
    companyName: str
    # o valor líquido (o que de fato se paga); o valor principal vem em grossAmount
    amount: Decimal
    grossAmount: Decimal
    paid: Decimal
    pending: Decimal
    projectPart: ProjectPart | None = None
    docsLate: bool
    barcode: str | None
    itemCount: int
    canPayDirectly: bool
    # lançamento de incentivos baixado só pelos comprovantes Pix (27/11/2026)
    paidByReceipts: bool = False
    canReplace: bool
    replaces: Decimal | None
    # conta Do Connect (fase 3): quando a planilha foi baixada e se a conta mudou depois dela
    sheetGeneratedAt: datetime | None = None
    sheetOutdated: bool = False
    # nulo em conta avulsa
    series: SeriesInfo | None = None
    # documentos anexados (o clipe da lista fica verde quando há algum)
    attachmentCount: int = 0
    # o que a edição em lote, conta por conta, mostra para mudar (18/11)
    supplierId: int | None = None
    payOn: date | None = None
    competence: str | None = None
    notes: str | None = None


class ValueCount(BaseModel):
    value: Decimal
    count: int


class PayableList(BaseModel):
    today: date
    rangeStart: date | None
    rangeEnd: date | None
    items: list[PayableRow]
    total: int
    page: int
    pageSize: int
    filteredAmount: Decimal
    filteredPaid: Decimal
    filteredPending: Decimal
    indicators: dict[Indicator, ValueCount]
    tabs: dict[Tab, int]


class PayableItemOut(BaseModel):
    id: int
    name: str
    documentType: str
    amount: Decimal
    invoiceNumber: str | None
    invoiceStatus: str | None
    invoiceDate: date | None
    grossAmount: Decimal | None
    surveyDate: date | None
    paidOn: date | None
    # a chave Pix já mascarada ("419***78"); nunca a completa
    pixMasked: str | None = None


class PaymentOut(BaseModel):
    id: int
    kind: str
    reversesId: int | None
    reversed: bool
    paidOn: date
    amount: Decimal
    surcharge: Decimal
    discount: Decimal
    bankAccountName: str
    paymentMethodName: str
    transactionId: str | None
    note: str | None
    # a pessoa que este Pix pagou, na baixa pelos comprovantes (27/11/2026)
    itemName: str | None = None
    # quem lançou a baixa e quando (pedido do Bruno, 03/12)
    createdByName: str
    createdAt: datetime
    # baixa por comprovante na conta Do Connect (fase 4): a referência e o estado lá, e o do último
    # pedido para desfazer (pendente_envio, enviada, aplicada, recusada)
    connectRef: str | None = None
    connectStatus: str | None = None
    reversalStatus: str | None = None
    reversalMessage: str | None = None
    canUndo: bool = False


class EventOut(BaseModel):
    userName: str
    text: str
    createdAt: datetime


class AttachmentOut(BaseModel):
    id: int
    name: str
    kind: str
    size: int
    contentType: str
    uploadedBy: str
    createdAt: datetime
    # o comprovante Pix de uma pessoa do lançamento (27/11/2026); nulo no documento da conta
    itemId: int | None = None


class AttachmentUpdate(BaseModel):
    """Renomear o documento e/ou mudar o tipo dele. O que não vier fica como está."""

    name: Annotated[str, StringConstraints(max_length=255)] | None = None
    kind: str | None = None


class PayableDetail(PayableRow):
    company_id: int
    # os cadastros pelo id, para a tela de edição já abrir preenchida
    supplierId: int | None
    categoryId: int
    costCenterId: int
    paymentMethodId: int
    unitId: int
    unitName: str
    issueDate: date
    competence: str | None
    documentDate: date | None
    docsReceivedOn: date | None
    payOn: date | None
    isTransfer: bool
    notes: str | None
    # quem incluiu e quem mexeu por último (nulo em conta que veio do Connect, sem pessoa)
    createdAt: datetime
    createdBy: str | None
    updatedAt: datetime
    updatedBy: str | None
    items: list[PayableItemOut]
    payments: list[PaymentOut]
    events: list[EventOut]
    attachments: list[AttachmentOut]
    adjustments: list[AdjustmentOut]


class CodeName(BaseModel):
    id: int
    name: str


class CostCenterOut(CodeName):
    code: str | None
    parentId: int | None
    # com o código e o caminho: 001.001 · Administrativo › Adm_Geral
    label: str


class CategoryOut(CodeName):
    code: str
    kind: str


class SupplierOut(CodeName):
    nickname: str


class UnitOut(CodeName):
    companyId: int


class BankAccountOut(CodeName):
    companyId: int
    # o código do sistema antigo: a tela mostra "1 · Banco Itaú" (02/12)
    legacyCode: str | None = None


class ConnectProjectInfo(BaseModel):
    """O que veio do P+ Connect no projeto: só leitura no Financeiro (ADR 0031, 02/12)."""

    projectId: int
    code: str | None = None
    roc: str | None = None
    status: str | None = None
    clientCode: str | None = None
    clientName: str | None = None
    startDate: date | None = None
    finishDate: date | None = None
    paymentTermDays: int | None = None
    valuePerInterview: Decimal | None = None
    budget: Decimal | None = None
    syncedAt: datetime | None = None


class ProjectOut(BaseModel):
    id: int
    code: str
    title: str
    status: str
    projectType: str | None
    hasIncentive: bool
    incentiveDays: int | None
    # inativo não aparece nas escolhas de lançamento novo (18/11)
    active: bool = True
    # padrão do lançamento (testes de 16/11): nulos nos projetos ainda sem cadastro completo
    customerId: int | None = None
    unitId: int | None = None
    costCenterId: int | None = None
    # como no sistema antigo (24/11)
    notes: str | None = None
    legacyCode: str | None = None
    # a empresa do projeto (a da unidade; no projeto do Connect, a ligada ao `company` dele)
    companyId: int | None = None
    # o projeto que veio do P+ Connect, com o que veio de lá; nulo no cadastrado aqui (ADR 0031)
    connect: ConnectProjectInfo | None = None


class Reference(BaseModel):
    companies: list[CodeName]
    units: list[UnitOut]
    costCenters: list[CostCenterOut]
    categories: list[CategoryOut]
    paymentMethods: list[CodeName]
    bankAccounts: list[BankAccountOut]
    suppliers: list[SupplierOut]
    customers: list[SupplierOut]
    projects: list[ProjectOut]
    # os percentuais que a conta a receber nova já traz calculados (até 08/12/2026, a conta a pagar)
    taxRates: list[TaxRateOut]


class AttentionItem(BaseModel):
    kind: Literal["vencidas", "hoje", "devolvida", "connect", "conferencia-connect", "provisoes"]
    title: str
    text: str
    link: str
    action: str


class CashflowWeek(BaseModel):
    label: str
    # entradas e saldo: nulos para quem não abre o Fluxo de caixa
    inflow: Decimal | None
    outflow: Decimal
    provision: Decimal
    balance: Decimal | None


class UpcomingEntry(BaseModel):
    id: int
    type: str
    payee: str
    description: str
    dueDate: date
    situation: str
    pending: Decimal


class HomeSummary(BaseModel):
    today: date
    overdue: ValueCount
    nextSevenDays: ValueCount
    payablesBadge: int
    attention: list[AttentionItem]
    # nulos para quem não abre Contas a receber e o Fluxo de caixa
    receivablesOpen: ValueCount | None
    bankBalance: ValueCount | None
    cashflow: list[CashflowWeek]
    upcoming: list[UpcomingEntry]


ImportKind = Literal["incentivos", "folha"]


class ImportFields(BaseModel):
    kind: ImportKind
    # Cada campo aceita mais de um cadastro. Vazio = todos os que a planilha trouxer, na coluna
    # de mesmo nome; sem a coluna, é preciso marcar exatamente um.
    projectIds: list[int] = Field(default_factory=list, max_length=50)
    companyIds: list[int] = Field(default_factory=list, max_length=50)
    unitIds: list[int] = Field(default_factory=list, max_length=50)
    costCenterIds: list[int] = Field(default_factory=list, max_length=50)
    categoryIds: list[int] = Field(default_factory=list, max_length=50)
    paymentMethodIds: list[int] = Field(default_factory=list, max_length=50)
    # Só a folha pede: no incentivo, a descrição e o vencimento saem do cronograma.
    description: str | None = Field(default=None, max_length=200)
    dueDate: date | None = None


class ImportLine(BaseModel):
    line: int
    name: str
    documentType: str
    invoiceNumber: str | None
    gross: Decimal | None
    amount: Decimal | None
    surveyDate: date | None
    payDate: date | None
    payDateGiven: bool
    projectCode: str | None
    # Empresa, unidade, centro de custo, categoria e forma que a planilha disse, só dos campos
    # que vieram em coluna.
    classification: str | None
    skipped: bool
    # A planilha diz que a pessoa já recebeu: fica de fora, para não pagar duas vezes.
    alreadyPaid: bool = False
    errors: list[str]


class ImportShift(BaseModel):
    # a data da planilha que caía em dia não útil, e por quê ("sábado", "feriado: Finados"...)
    day: date
    reason: str


class ImportGroup(BaseModel):
    projectId: int
    projectCode: str
    projectTitle: str
    classification: str
    payDate: date
    surveyDates: list[date]
    count: int
    total: Decimal
    source: str
    # datas da planilha deste grupo que foram para o próximo dia útil
    shifts: list[ImportShift] = []


class ImportProject(BaseModel):
    id: int
    code: str
    title: str
    projectType: str | None
    deadlineDays: int | None
    missingDeadline: bool
    count: int
    total: Decimal


class ImportPreview(BaseModel):
    kind: ImportKind
    columns: list[str]
    hasProjectColumn: bool
    hasClassificationColumns: bool
    projects: list[ImportProject]
    missingDeadline: bool
    alreadyImported: bool
    total: Decimal
    goodCount: int
    errorCount: int
    skippedCount: int
    alreadyPaidCount: int = 0
    # Quantos lançamentos vão ser criados: um por classificação e data (incentivo) ou um por
    # classificação (folha).
    payableCount: int
    # Quantas linhas tinham data de pagamento em dia não útil e foram para o próximo dia útil
    shiftedCount: int = 0
    groups: list[ImportGroup]
    lines: list[ImportLine]


class ImportResult(BaseModel):
    count: int
    items: int
    total: Decimal


# ---- Relatório do sistema antigo ("Lançamentos a Pagar" do SGE4B) ----


class ReportFields(BaseModel):
    """O que a pessoa marcou na tela: os padrões para o que o relatório não diz, ou diz com um
    nome que não existe nos cadastros. A empresa vem da unidade."""

    categoryId: int | None = None
    paymentMethodId: int | None = None
    unitId: int | None = None
    costCenterId: int | None = None
    projectId: int | None = None
    bankAccountId: int | None = None
    # Linha paga (R$ Pago) cria também a baixa; desligado, tudo entra a pagar.
    registerPayments: bool = True


class ReportLine(BaseModel):
    line: int
    scheduled: date | None
    dueDate: date | None
    paidOn: date | None
    supplier: str
    description: str
    net: Decimal | None
    paid: Decimal
    # Empresa · unidade · centro de custo · plano de contas que a conta vai ter
    classification: str | None
    account: str | None
    project: str | None
    # Entra com a baixa (linha paga e a opção ligada)
    willPay: bool
    # Fora sem ser erro: "Cancelada no relatório" ou "Já importada antes"
    skipped: str | None
    # O que o sistema decidiu sozinho (padrão usado, fornecedor só com o nome, sem projeto)
    notes: list[str]
    errors: list[str]


class ReportPreview(BaseModel):
    columns: list[str]
    goodCount: int
    paidCount: int
    pendingCount: int
    errorCount: int
    cancelledCount: int
    alreadyCount: int
    supplierOnlyNameCount: int
    noProjectCount: int
    usedDefaultCount: int
    total: Decimal
    paidTotal: Decimal
    pendingTotal: Decimal
    lines: list[ReportLine]


class ReportResult(BaseModel):
    count: int
    paidCount: int
    total: Decimal
    paidTotal: Decimal
    pendingTotal: Decimal


# ---- Recorrência ----

SeriesScope = Literal["only", "following", "open"]


class OccurrenceEdit(BaseModel):
    """Ajuste de uma linha da tabela simulada, antes de salvar."""

    index: int = Field(ge=1)
    dueDate: date | None = None
    amount: Money | None = None


class RecurrenceIn(BaseModel):
    kind: RecurrenceKind
    # total de ocorrências, a primeira incluída
    count: int = Field(ge=2, le=60)
    estimated: bool = False
    occurrences: list[OccurrenceEdit] | None = None


class RecurringCreate(PayableCreate):
    recurrence: RecurrenceIn


class SimulateIn(BaseModel):
    kind: RecurrenceKind
    startDate: date
    count: int = Field(ge=2, le=60)
    amount: Money


class OccurrenceOut(BaseModel):
    index: int
    dueDate: date
    amount: Decimal
    # o vencimento que caiu em dia não útil e foi para o próximo dia útil, e por quê
    movedFrom: date | None = None
    movedReason: str | None = None


class SeriesEdit(BaseModel):
    scope: SeriesScope
    amount: Money | None = None
    description: ShortText | None = None


class SeriesCancel(BaseModel):
    scope: Literal["following", "open"]
    reason: Reason


class SeriesCreated(BaseModel):
    seriesId: int
    ids: list[int]


class SeriesResult(BaseModel):
    count: int


class PrintTable(BaseModel):
    """O que a impressão mostra: o título com os filtros, as colunas, as linhas e os totais."""

    title: str
    headers: list[str]
    rows: list[list[str]]
    # um por coluna; vazio onde não é dinheiro
    totals: list[str]


class SeriesOccurrence(BaseModel):
    """Uma linha da aba Repetir: a ocorrência da série como está hoje."""

    id: int
    index: int
    dueDate: date
    description: str
    # o valor líquido: o que de fato se paga ou se recebe
    amount: Decimal
    situation: str


# ---- Baixa do lançamento de incentivos pelos comprovantes Pix (27/11/2026) ----


class ReceiptMatchItem(BaseModel):
    itemId: int
    name: str
    amount: Decimal
    pixMasked: str | None
    # bate | valor_diferente | sem_comprovante | sem_chave
    status: str
    statusText: str
    receiptAmount: Decimal | None
    paidOn: date | None
    file: str | None
    page: int | None


class ReceiptExtra(BaseModel):
    """Comprovante que não entra na baixa. O nome lido só vem quando a chave não é de ninguém."""

    file: str
    page: int
    amount: Decimal | None
    pixMasked: str | None
    payeeName: str | None
    # erro_leitura | repetido | ja_usado | outra_chave | a_mais
    status: str
    message: str


class ReceiptMatch(BaseModel):
    payableId: int
    pending: Decimal
    receiptsTotal: Decimal
    count: int
    matched: int
    ready: bool
    # comprovantes de quem já foi pago nesta conta: não entram na conferência nem travam a baixa
    ignored: int = 0
    blockers: list[str]
    items: list[ReceiptMatchItem]
    extras: list[ReceiptExtra]


class ReceiptPaymentResult(BaseModel):
    count: int
    total: Decimal
