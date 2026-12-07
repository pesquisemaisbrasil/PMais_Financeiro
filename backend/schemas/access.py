from datetime import datetime

from pydantic import BaseModel, Field


class ScreenOut(BaseModel):
    id: str
    label: str


class PersonOut(BaseModel):
    id: int
    name: str
    email: str
    role: str
    roleLabel: str
    blockedScreens: list[str]
    # admin só muda as telas de usuário; ninguém muda as próprias nem as do super admin
    canEdit: bool
    # as empresas que a pessoa vê (None é todas) e se quem está olhando pode mudar
    companyIds: list[int] | None
    canEditCompanies: bool
    # só o super admin muda o nível, entre Usuário e Admin, e não o próprio (07/12)
    canChangeRole: bool


class CompanyChoice(BaseModel):
    id: int
    name: str


class PeopleOut(BaseModel):
    screens: list[ScreenOut]
    companies: list[CompanyChoice]
    people: list[PersonOut]
    # só o super admin cadastra pessoas (07/12)
    canAddPeople: bool


class PersonIn(BaseModel):
    """Cadastrar pessoa (só o super admin). Nome, e-mail e nível são conferidos no serviço, com a
    mensagem em português; aqui só o teto do tamanho."""

    name: str = Field(max_length=500)
    email: str = Field(max_length=254)
    # financeiro (Usuário) ou admin; o super admin continua no comando do servidor
    role: str = Field(max_length=20)
    # código do autenticador de quem cadastra; obrigatório para quem tem MFA
    code: str | None = None


class PersonCreatedOut(BaseModel):
    person: PersonOut
    # mostrada uma vez só, para o super admin passar à pessoa; o banco guarda só o hash
    temporaryPassword: str


class RoleIn(BaseModel):
    role: str = Field(max_length=20)
    code: str | None = None


class PasswordResetIn(BaseModel):
    # código do autenticador de quem redefine; obrigatório para quem tem MFA
    code: str | None = None


class PasswordResetOut(BaseModel):
    # mostrada uma vez só, para o admin passar à pessoa; o banco guarda só o hash
    temporaryPassword: str


class CompaniesIn(BaseModel):
    # None é todas as empresas
    companyIds: list[int] | None = Field(max_length=200)


class ScreensIn(BaseModel):
    blocked: list[str] = Field(max_length=20)


class DemandOut(BaseModel):
    id: int
    kind: str
    kindLabel: str
    description: str
    page: str
    sender: str
    createdAt: datetime
    fileName: str
    contentType: str
    size: int
    # concluída pelo super admin (19/11): quando e por quem
    doneAt: datetime | None = None
    doneBy: str | None = None
