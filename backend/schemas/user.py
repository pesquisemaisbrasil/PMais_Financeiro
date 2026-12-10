from pydantic import BaseModel, ConfigDict, Field


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    role: str
    # a tela pede o código do autenticador para confirmar baixa só de quem tem MFA
    mfaEnabled: bool = False
    # o menu esconde e o endereço não abre as telas bloqueadas pelo admin
    blockedScreens: list[str] = []
    # as empresas liberadas (core/company_scope); None é todas
    companyIds: list[int] | None = None
    # passeios já vistos: o passeio abre sozinho só para quem ainda não viu ("*" é todos)
    toursSeen: list[str] = []


class TourSeenIn(BaseModel):
    # "geral" ou o endereço da tela (ex.: /contas-a-pagar)
    tour: str = Field(pattern=r"^(geral|/[a-z0-9-]+(/[a-z0-9-]+)*)$", max_length=60)


def validate_password_strength(value: str) -> str:
    errors = []
    if not 8 <= len(value) <= 72:
        errors.append("precisa ter de 8 a 72 caracteres")
    if any(c.isspace() for c in value):
        errors.append("não pode conter espaços")
    if not any(c.isupper() for c in value):
        errors.append("precisa ter pelo menos uma letra maiúscula")
    if not any(c.islower() for c in value):
        errors.append("precisa ter pelo menos uma letra minúscula")
    if not any(c.isdigit() for c in value):
        errors.append("precisa ter pelo menos um número")
    if not any(not c.isalnum() for c in value):
        errors.append("precisa ter pelo menos um caractere especial")
    if len(set(value)) < 4:
        errors.append("não pode ser uma sequência repetitiva/pouco variada")

    common_passwords = {"password", "12345678", "qwerty123", "senha123", "admin123"}
    if value.lower() in common_passwords:
        errors.append("é muito comum, escolha uma senha mais forte")

    if errors:
        raise ValueError("Senha " + "; ".join(errors))
    return value
