from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from schemas.dre import DreLineKey

RecordKind = Literal[
    "suppliers",
    "customers",
    "categories",
    "categoryGroups",
    "companies",
    "units",
    "costCenters",
    "bankAccounts",
    "paymentMethods",
]


class RecordIn(BaseModel):
    name: str = Field(max_length=200)
    nickname: str | None = Field(default=None, max_length=100)
    code: str | None = Field(default=None, max_length=20)
    # o código no sistema antigo (empresa e unidade, 24/11); o `code` gerado continua
    legacyCode: str | None = Field(default=None, max_length=20)
    companyId: int | None = None
    # só na conta do plano de contas: o grupo dela (24/11; vazio = sem grupo)
    groupId: int | None = None
    # no grupo e na conta do plano de contas: a linha do DRE (na conta, vazio = a do grupo)
    dreLine: DreLineKey | None = None
    document: str | None = Field(default=None, max_length=30)
    # pessoa física (PF) ou jurídica (PJ); PF não tem documento, porque CPF não é guardado
    personType: Literal["PF", "PJ"] | None = None
    # só na empresa: qual empresa do P+ Connect ela é (o `company` do projeto, ADR 0031)
    connectCompany: Literal["pesquisemais", "ihea"] | None = None
    # só no centro de custo: o principal em que ele fica embaixo (vazio = é um principal)
    parentId: int | None = None
    contactName: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=200)
    paymentTerms: str | None = Field(default=None, max_length=200)
    # só no cliente: o resto da ficha (IE, telefones, e-mail alternativo, observações e endereço)
    stateRegistration: str | None = Field(default=None, max_length=30)
    # só no cliente: de onde veio o cadastro, como no sistema antigo (24/11)
    origin: str | None = Field(default=None, max_length=100)
    phone2: str | None = Field(default=None, max_length=30)
    phone3: str | None = Field(default=None, max_length=30)
    emailAlt: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=1000)
    addressCountry: str | None = Field(default=None, max_length=60)
    addressZip: str | None = Field(default=None, max_length=12)
    addressStreet: str | None = Field(default=None, max_length=150)
    addressNumber: str | None = Field(default=None, max_length=20)
    addressComplement: str | None = Field(default=None, max_length=100)
    addressDistrict: str | None = Field(default=None, max_length=80)
    addressCity: str | None = Field(default=None, max_length=80)
    addressState: str | None = Field(default=None, max_length=2)
    # só na conta do plano de contas: despesa (padrão) ou receita
    kind: Literal["despesa", "receita"] | None = None
    # só na conta bancária: banco, agência, conta, tipo (padrão corrente) e saldo inicial com a data
    bankName: str | None = Field(default=None, max_length=60)
    agency: str | None = Field(default=None, max_length=20)
    accountNumber: str | None = Field(default=None, max_length=30)
    # os tipos do sistema antigo (24/11): CC, CI, Interna e Crédito (cartão)
    accountType: Literal["cc", "ci", "interna", "credito"] | None = None
    # só na conta bancária: se entra no fluxo de caixa (vazio = sim)
    impactsCashFlow: bool | None = None
    openingBalance: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    openingDate: date | None = None


class CnpjOut(BaseModel):
    """O que a Receita diz do CNPJ, para a tela preencher e a pessoa editar antes de salvar."""

    cnpj: str
    name: str
    nickname: str
    situation: str


class RecordOut(BaseModel):
    id: int
    name: str
    active: bool
    inUse: bool
    nickname: str | None
    code: str | None
    legacyCode: str | None
    companyId: int | None
    groupId: int | None
    dreLine: str | None
    parentId: int | None
    document: str | None
    personType: str | None
    connectCompany: str | None
    contactName: str | None
    phone: str | None
    email: str | None
    paymentTerms: str | None
    stateRegistration: str | None
    origin: str | None
    phone2: str | None
    phone3: str | None
    emailAlt: str | None
    notes: str | None
    addressCountry: str | None
    addressZip: str | None
    addressStreet: str | None
    addressNumber: str | None
    addressComplement: str | None
    addressDistrict: str | None
    addressCity: str | None
    addressState: str | None
    kind: str | None
    bankName: str | None
    agency: str | None
    accountNumber: str | None
    accountType: str | None
    impactsCashFlow: bool | None
    openingBalance: Decimal | None
    openingDate: date | None


class ActiveIn(BaseModel):
    active: bool


ProjectType = Literal["Health", "CATI", "Consumo", "Outro"]


class ProjectIncentive(BaseModel):
    projectType: ProjectType | None = None
    hasIncentive: bool
    incentiveDays: int | None = Field(default=None, ge=1, le=30)


class ProjectIn(ProjectIncentive):
    """O projeto cadastrado no Financeiro (provisório até o Connect mandar; ADR 0021)."""

    # o número do projeto, como o financeiro usa ("1804"); só letras, números, ponto e traço
    code: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=20, pattern=r"^[\w.-]+$"),
    ]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    # Obrigatórios no cadastro (18/11). Opcionais aqui para a recusa sair em pt-BR, no serviço.
    customerId: int | None = None
    unitId: int | None = None
    costCenterId: int | None = None
    # Só a edição muda: o projeto novo nasce ativo.
    active: bool = True
    # Como no sistema antigo (24/11)
    notes: str | None = Field(default=None, max_length=1000)
    legacyCode: str | None = Field(default=None, max_length=20)
