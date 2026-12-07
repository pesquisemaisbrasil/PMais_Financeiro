"""O código do autenticador pedido de novo nas ações sensíveis (spec acesso-e-auditoria)."""

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from models.user import User
from services import mfa

NEEDS_AUTHENTICATOR = "Para isso, cadastre o autenticador: ele pede o código de novo a cada vez"


def _verify(db: Session, user: User, code: str | None) -> None:
    """O código errado responde 422, não 401: com 401 a tela renovava a sessão e mandava o mesmo
    código de novo, e cada erro contava duas tentativas (revisão de 04/12)."""
    try:
        mfa.verify_code(db, user, code or "")
    except mfa.MfaLocked as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Muitas tentativas — aguarde alguns minutos"
        ) from exc
    except mfa.InvalidMfaCode as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Código de verificação inválido"
        ) from exc


def check_code(db: Session, user: User, code: str | None) -> None:
    """Só para a baixa (Confirmar baixa): quem tem MFA digita o código de novo; quem entrou por
    Google ou Microsoft e não tem TOTP segue sem etapa extra até a decisão da Q20. A exceção vale
    só para a baixa: as outras ações sensíveis usam `require_code`."""
    if user.mfaEnabledAt is None:
        return
    _verify(db, user, code)


def require_authenticator(user: User) -> None:
    """Sem autenticador cadastrado, a ação é recusada (403) antes de qualquer outra conferência."""
    if user.mfaEnabledAt is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, NEEDS_AUTHENTICATOR)


def require_code(db: Session, user: User, code: str | None) -> None:
    """Redefinir senha, cadastrar pessoa e mudar o nível (revisão de 07/12): o código do
    autenticador é obrigatório, inclusive para quem entrou por Google ou Microsoft."""
    require_authenticator(user)
    _verify(db, user, code)
