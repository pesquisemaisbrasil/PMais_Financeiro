import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt import PyJWTError
from sqlalchemy.orm import Session

from core import company_scope
from core.config import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    ALGORITHM,
    JWT_AUDIENCE,
    JWT_ISSUER,
    REFRESH_TOKEN_EXPIRE_DAYS,
    SECRET_KEY,
    SESSION_IDLE_MINUTES,
)
from core.security import dummy_verify_password, hash_password, hash_token, verify_password
from db.connection import get_db
from models.login_event import LoginEvent
from models.refresh_token import RefreshToken
from models.user import User
from services.login_events import record_login_event

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/token")

ACCESS_TOKEN_TYPE = "access"
MFA_TOKEN_TYPE = "mfa_pending"
MFA_TOKEN_EXPIRE_MINUTES = 5


def normalize_email(email: str) -> str:
    return email.strip().lower()


def as_utc(value: datetime) -> datetime:
    """O SQLite devolve data sem fuso; o Postgres, com."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def check_credentials(
    db: Session, email: str, password: str
) -> tuple[User | None, str | None, int | None]:
    """(usuário, motivo da recusa, id da conta identificada). O motivo só vai para
    `login_events`: a resposta ao cliente continua o mesmo 401 genérico."""
    user = db.query(User).filter(User.email == email).first()
    if not user:
        dummy_verify_password()
        return None, "unknown_account", None
    if not verify_password(password, user.passwordHash):
        return None, "wrong_password", user.id
    # inativo recebe o mesmo 401 genérico: não revela que a conta existe
    if user.status != "active":
        return None, "inactive_account", user.id
    return user, None, user.id


def _create_token(user_id: int, token_type: str, lifetime: timedelta, via_sso: bool = False) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "type": token_type,
        "iat": now,
        "exp": now + lifetime,
    }
    if via_sso:
        payload["sso"] = True
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def create_access_token(user_id: int, via_sso: bool = False) -> str:
    return _create_token(
        user_id, ACCESS_TOKEN_TYPE, timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES), via_sso
    )


def _password_fingerprint(password_hash: str) -> str:
    """Marca da senha atual, com a chave do servidor: não revela nada da senha nem do hash."""
    return hmac.new(SECRET_KEY.encode(), password_hash.encode(), hashlib.sha256).hexdigest()[:32]


def create_mfa_token(user: User) -> str:
    """Token parcial do login (5 minutos). Leva a marca da senha com que foi emitido: se a senha
    muda (redefinida, ou a inicial trocada), os tokens parciais de antes deixam de valer."""
    now = datetime.now(UTC)
    payload = {
        "sub": str(user.id),
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "type": MFA_TOKEN_TYPE,
        "pwd": _password_fingerprint(user.passwordHash),
        "iat": now,
        "exp": now + timedelta(minutes=MFA_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _decode_token(token: str, token_type: str) -> dict[str, Any] | None:
    """Conteúdo do token, se for válido e do tipo pedido: o token parcial do MFA nunca serve
    como token de acesso, e vice-versa."""
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            audience=JWT_AUDIENCE,
            issuer=JWT_ISSUER,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
        int(payload["sub"])
    except (PyJWTError, ValueError):
        return None
    return payload if payload.get("type") == token_type else None


def issue_tokens(
    db: Session, user_id: int, family_id: str | None = None, via_sso: bool = False
) -> tuple[str, str]:
    refresh_token = secrets.token_urlsafe(48)
    db.add(
        RefreshToken(
            user_id=user_id,
            familyId=family_id or uuid.uuid4().hex,
            tokenHash=hash_token(refresh_token),
            expiresAt=datetime.now(UTC) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
            revoked=False,
            viaSso=via_sso,
        )
    )
    db.commit()
    return create_access_token(user_id, via_sso), refresh_token


def _find_refresh_token(db: Session, token: str) -> RefreshToken | None:
    # FOR UPDATE: duas renovações simultâneas do mesmo token não passam as duas
    return (
        db.query(RefreshToken)
        .filter(RefreshToken.tokenHash == hash_token(token))
        .with_for_update()
        .first()
    )


def _revoke_family(db: Session, family_id: str) -> None:
    db.query(RefreshToken).filter(RefreshToken.familyId == family_id).update(
        {RefreshToken.revoked: True}
    )
    db.commit()


def rotate_refresh_token(db: Session, token: str) -> tuple[str, str] | None:
    db_token = _find_refresh_token(db, token)
    if db_token is None:
        return None
    if db_token.revoked:
        # Token já trocado que reaparece foi roubado ou repetido: não dá para saber
        # quem é o dono legítimo, então a sessão inteira cai.
        logger.warning("Reuso de refresh token: família revogada")
        _revoke_family(db, db_token.familyId)
        return None
    if as_utc(db_token.expiresAt) < datetime.now(UTC):
        return None
    # Cada renovação cria um token novo: a idade dele é o tempo sem uso. Parada há mais de 2 horas,
    # a sessão cai inteira (reunião de 26/11/2026).
    if as_utc(db_token.createdAt) < datetime.now(UTC) - timedelta(minutes=SESSION_IDLE_MINUTES):
        _revoke_family(db, db_token.familyId)
        return None

    # Conta desativada não renova sessão (mesmo 401 genérico do login). Sem MFA, só quem
    # entrou pelo Google ou pela Microsoft, porque o segundo fator foi o deles.
    user = db.query(User).filter(User.id == db_token.user_id).first()
    if (
        user is None
        or user.status != "active"
        or (user.mfaEnabledAt is None and not db_token.viaSso)
    ):
        _revoke_family(db, db_token.familyId)
        return None

    db_token.revoked = True
    return issue_tokens(db, user.id, db_token.familyId, db_token.viaSso)


def revoke_session(db: Session, token: str) -> None:
    db_token = _find_refresh_token(db, token)
    if db_token is not None:
        _revoke_family(db, db_token.familyId)


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Session = Depends(get_db),
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Não foi possível validar as credenciais",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = _decode_token(token, ACCESS_TOKEN_TYPE)
    if payload is None:
        raise credentials_exception
    # papel, status e MFA vêm do banco a cada requisição: desativar ou resetar vale na hora
    user = db.query(User).filter(User.id == int(payload["sub"])).first()
    if (
        user is None
        or user.status != "active"
        or (user.mfaEnabledAt is None and not payload.get("sso"))
    ):
        raise credentials_exception
    # daqui em diante, o pedido só enxerga as empresas liberadas para a pessoa (ADR 0029)
    company_scope.apply(db, user.companyIds)
    return user


INITIAL_PASSWORD_PENDING = "Troque a senha inicial antes de continuar"


def get_password_pending_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Session = Depends(get_db),
) -> User:
    """A conta do token parcial do login, mesmo com a senha inicial ainda por trocar: só a troca da
    senha inicial usa direto. O resto do login passa por `get_mfa_pending_user`."""
    denied = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Código de verificação inválido",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = _decode_token(token, MFA_TOKEN_TYPE)
    if payload is None:
        raise denied
    # FOR UPDATE: dois envios simultâneos do mesmo código não passam os dois
    user = db.query(User).filter(User.id == int(payload["sub"])).with_for_update().first()
    if user is None or user.status != "active":
        raise denied
    # emitido com outra senha: quem entrou com a senha esquecida não troca a provisória
    if not hmac.compare_digest(
        str(payload.get("pwd", "")), _password_fingerprint(user.passwordHash)
    ):
        raise denied
    return user


def get_mfa_pending_user(
    user: Annotated[User, Depends(get_password_pending_user)],
) -> User:
    # Com a senha inicial, nem o autenticador nem a sessão abrem: a troca vem antes, no servidor
    # também (quem pular a tela continua barrado aqui).
    if user.mustChangePassword:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=INITIAL_PASSWORD_PENDING)
    return user


class InitialPasswordDone(Exception):
    """A senha inicial já foi trocada: o token parcial é de antes da troca."""


class SameAsInitialPassword(Exception):
    """A senha nova é igual à inicial."""


def reset_password(db: Session, user: User, temporary_password: str) -> None:
    """Esqueceu a senha: põe uma senha provisória, que só vale até a pessoa criar a dela no próximo
    login (o mesmo passo da senha inicial), e derruba as sessões abertas. A força da senha já foi
    conferida. O autenticador e os navegadores liberados ficam como estão."""
    user.passwordHash = hash_password(temporary_password)
    user.mustChangePassword = True
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False)
    ).update({RefreshToken.revoked: True}, synchronize_session=False)
    db.commit()


def change_initial_password(db: Session, user: User, new_password: str) -> None:
    """Troca a senha inicial de primeiro acesso pela da pessoa. A força da senha nova já foi
    conferida. Derruba qualquer sessão que a conta tivesse (não deveria haver)."""
    if not user.mustChangePassword:
        raise InitialPasswordDone
    if verify_password(new_password, user.passwordHash):
        raise SameAsInitialPassword
    user.passwordHash = hash_password(new_password)
    user.mustChangePassword = False
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False)
    ).update({RefreshToken.revoked: True}, synchronize_session=False)
    db.commit()


RESET_REQUEST = "password_reset_requested"
RESET_REQUEST_EVERY = timedelta(hours=1)


def request_password_reset(db: Session, email: str) -> None:
    """ "Esqueci minha senha" (06/12/2026): avisa os administradores que podem redefinir a senha da
    pessoa, que em Acessos geram uma senha provisória. Quem pediu não recebe nada que diga se o
    e-mail existe (a resposta da rota é sempre a mesma). Um aviso por pessoa a cada hora, para
    ninguém encher os avisos dos admins."""
    # aqui dentro: core.permissions importa este módulo, e os avisos importam core.permissions
    from services.notifications import notify_admins

    user = db.query(User).filter(User.email == normalize_email(email)).first()
    if user is None or user.status != "active":
        # o mesmo trabalho do e-mail que existe (grava e dá commit): o tempo da resposta não diz se
        # a conta existe (revisão de 07/12)
        record_login_event(db, user_id=None, success=False, reason=RESET_REQUEST)
        return
    since = datetime.now(UTC) - RESET_REQUEST_EVERY
    recent = (
        db.query(LoginEvent.id)
        .filter(
            LoginEvent.user_id == user.id,
            LoginEvent.reason == RESET_REQUEST,
            LoginEvent.createdAt >= since,
        )
        .first()
    )
    if recent is not None:
        return
    # o pedido é anônimo: o aviso não afirma que foi a pessoa (revisão de 07/12)
    title = f"Pedido de senha nova para {user.name}, feito na tela de login"
    if user.role == "superadmin":
        # a de super admin não se redefine pela tela, só pelo comando do servidor
        roles: tuple[str, ...] = ("superadmin",)
        text = (
            f"Alguém pediu uma senha nova para {user.email}. A senha de super admin só se redefine "
            "pelo comando do servidor (make redefinir-senha). Confirme antes com a pessoa."
        )
    else:
        # o admin redefine a de usuário com autenticador; o resto, só o super admin (Acessos)
        by_admin = user.role == "financeiro" and user.mfaEnabledAt is not None
        roles = ("superadmin", "admin") if by_admin else ("superadmin",)
        text = (
            f"Alguém pediu uma senha nova para {user.email}. Confirme com a pessoa por um canal "
            "que você já conhece. Depois, em Acessos, na aba Pessoas e telas, use o botão Senha "
            "na linha dela e passe a senha provisória em mãos ou por telefone."
        )
    notify_admins(
        db,
        "password_reset_request",
        title[:255],
        text[:500],
        "/acessos",
        except_user_id=user.id,
        roles=roles,
    )
    # sem e-mail nem IP: não conta como tentativa errada de login
    record_login_event(db, user_id=user.id, success=False, reason=RESET_REQUEST)


# o bastante para todos os passeios das telas, com folga
MAX_TOURS_SEEN = 50


class TooManyTours(Exception):
    """A lista de passeios vistos da pessoa já está cheia."""


def mark_tour_seen(db: Session, user: User, tour: str) -> User:
    """Passeio visto (09/12/2026): ele não abre mais sozinho para a pessoa, em nenhum computador.
    Quem já viu todos ("*") e o passeio já marcado não mudam nada."""
    db.refresh(user, with_for_update=True)
    seen = user.toursSeen
    if "*" in seen or tour in seen:
        db.rollback()
        return user
    if len(seen) >= MAX_TOURS_SEEN:
        db.rollback()
        raise TooManyTours
    user.toursSeenText = ",".join([*seen, tour])
    db.commit()
    db.refresh(user)
    return user
