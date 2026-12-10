from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from core.config import FRONTEND_URL, REFRESH_COOKIE_SECURE, REFRESH_TOKEN_EXPIRE_DAYS
from core.limiter import limiter
from core.security import hash_email
from db.connection import get_db
from models.user import User
from schemas.token import (
    ForgotPassword,
    InitialPassword,
    MfaChallenge,
    MfaCode,
    MfaSetup,
    Token,
    TokenWithRecoveryCodes,
)
from schemas.user import TourSeenIn, UserPublic, validate_password_strength
from services import browsers, mfa, sso
from services.auth import (
    InitialPasswordDone,
    SameAsInitialPassword,
    TooManyTours,
    change_initial_password,
    check_credentials,
    create_mfa_token,
    get_current_user,
    get_mfa_pending_user,
    get_password_pending_user,
    issue_tokens,
    mark_tour_seen,
    normalize_email,
    request_password_reset,
    revoke_session,
    rotate_refresh_token,
)
from services.login_events import record_login_event, too_many_failures

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "refresh_token"
RATE_LIMITED_DETAIL = "Muitas tentativas — aguarde alguns minutos"
INVALID_CODE_DETAIL = "Código de verificação inválido"
SSO_STATE_COOKIE = "sso_state"
SSO_COOKIE_PATH = "/auth/sso"


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        httponly=True,
        secure=REFRESH_COOKIE_SECURE,
        samesite="strict",
        path="/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        httponly=True,
        secure=REFRESH_COOKIE_SECURE,
        samesite="strict",
        path="/auth",
    )


def _client_info(request: Request) -> dict[str, str | None]:
    return {
        "ip": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
    }


def _set_browser_cookie(response: Response, value: str | None) -> None:
    """A marca do navegador (services/browsers.py). Lax, não Strict: precisa voltar também no
    retorno do login pelo provedor, que vem de outro site. Sozinha ela não abre sessão."""
    if not value:
        return
    response.set_cookie(
        browsers.COOKIE_NAME,
        value,
        max_age=browsers.COOKIE_MAX_AGE,
        httponly=True,
        secure=REFRESH_COOKIE_SECURE,
        samesite="lax",
        path="/auth",
    )


def _browser_denied(
    db: Session,
    request: Request,
    user: User,
    decision: browsers.Decision,
    recovery_codes: list[str] | None = None,
) -> JSONResponse:
    """Navegador ainda não liberado (ou recusado): sem sessão. O navegador guarda a marca, para o
    admin liberar justamente ele. No cadastro do autenticador, os códigos de recuperação vão junto:
    eles só aparecem uma vez."""
    record_login_event(
        db, user_id=user.id, success=False, reason=decision.reason, **_client_info(request)
    )
    content: dict[str, object] = {"detail": decision.detail, "browser": decision.status}
    if recovery_codes:
        content["recovery_codes"] = recovery_codes
    denied = JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content=content)
    _set_browser_cookie(denied, decision.cookie)
    return denied


def _start_session(
    db: Session, request: Request, response: Response, user: User, method: str | None = None
) -> str:
    """Só aqui o login termina: é o único caminho que grava o sucesso e entrega a sessão."""
    record_login_event(db, user_id=user.id, success=True, reason=method, **_client_info(request))
    access_token, refresh_token = issue_tokens(db, user.id)
    _set_refresh_cookie(response, refresh_token)
    return access_token


def _deny_mfa(db: Session, request: Request, user: User, reason: str, status_code: int) -> None:
    record_login_event(db, user_id=user.id, success=False, reason=reason, **_client_info(request))
    detail = RATE_LIMITED_DETAIL if status_code == 429 else INVALID_CODE_DETAIL
    raise HTTPException(status_code=status_code, detail=detail)


@router.post("/token", response_model=MfaChallenge)
@limiter.limit("5/minute")
def login_for_mfa_token(
    request: Request,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Session = Depends(get_db),
) -> MfaChallenge:
    email = normalize_email(form_data.username)
    email_hash = hash_email(email)

    if too_many_failures(db, email_hash, _client_info(request)["ip"]):
        # sem o hash: uma tentativa barrada não pode esticar o bloqueio
        record_login_event(
            db,
            user_id=None,
            success=False,
            reason="rate_limited",
            ip=_client_info(request)["ip"],
        )
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=RATE_LIMITED_DETAIL)

    user, reason, account_id = check_credentials(db, email, form_data.password)
    if not user:
        record_login_event(
            db,
            user_id=account_id,
            email_hash=email_hash,
            success=False,
            reason=reason,
            **_client_info(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-mail ou senha incorretos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return MfaChallenge(
        mfa_token=create_mfa_token(user),
        token_type="bearer",
        setup_required=user.mfaEnabledAt is None,
        password_change_required=user.mustChangePassword,
    )


@router.post(
    "/password/forgot",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    description="Esqueci minha senha: avisa os administradores, que geram uma senha provisória "
    "em Acessos. A resposta é sempre a mesma, exista o e-mail ou não",
)
@limiter.limit("5/hour")
def forgot_password(
    request: Request, body: ForgotPassword, db: Session = Depends(get_db)
) -> Response:
    request_password_reset(db, body.email)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/password/initial", response_model=MfaChallenge)
@limiter.limit("5/minute")
def set_initial_password(
    request: Request,
    body: InitialPassword,
    user: Annotated[User, Depends(get_password_pending_user)],
    db: Session = Depends(get_db),
) -> MfaChallenge:
    """Primeiro acesso: troca a senha inicial pela da pessoa e segue para o autenticador, com um
    token parcial novo (o da senha inicial pode estar perto de vencer)."""
    try:
        validate_password_strength(body.password)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    try:
        change_initial_password(db, user, body.password)
    except InitialPasswordDone as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="A senha inicial já foi trocada. Entre de novo."
        ) from exc
    except SameAsInitialPassword as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A senha nova precisa ser diferente da senha inicial",
        ) from exc
    return MfaChallenge(
        mfa_token=create_mfa_token(user),
        token_type="bearer",
        setup_required=user.mfaEnabledAt is None,
        password_change_required=False,
    )


@router.post("/token/mfa", response_model=Token)
@limiter.limit("5/minute")
def verify_mfa(
    request: Request,
    response: Response,
    body: MfaCode,
    user: Annotated[User, Depends(get_mfa_pending_user)],
    db: Session = Depends(get_db),
    browser_cookie: Annotated[str | None, Cookie(alias=browsers.COOKIE_NAME)] = None,
) -> Token | JSONResponse:
    method: str | None = None
    try:
        method = mfa.verify_code(db, user, body.code)
    except mfa.MfaLocked:
        _deny_mfa(db, request, user, "mfa_locked", status.HTTP_429_TOO_MANY_REQUESTS)
    except mfa.InvalidMfaCode:
        _deny_mfa(db, request, user, "wrong_mfa_code", status.HTTP_401_UNAUTHORIZED)
    decision = browsers.check(db, user, browser_cookie, **_client_info(request))
    if not decision.allowed:
        return _browser_denied(db, request, user, decision)
    access_token = _start_session(db, request, response, user, method or decision.reason)
    _set_browser_cookie(response, decision.cookie)
    return Token(access_token=access_token, token_type="bearer")


@router.post("/mfa/setup", response_model=MfaSetup)
@limiter.limit("20/minute")
def start_mfa_setup(
    request: Request,
    user: Annotated[User, Depends(get_mfa_pending_user)],
    db: Session = Depends(get_db),
) -> MfaSetup:
    try:
        secret, otpauth_uri = mfa.start_setup(db, user)
    except mfa.MfaAlreadyEnabled as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="O MFA já está cadastrado") from exc
    return MfaSetup(secret=secret, otpauth_uri=otpauth_uri)


@router.post("/mfa/setup/confirm", response_model=TokenWithRecoveryCodes)
@limiter.limit("5/minute")
def confirm_mfa_setup(
    request: Request,
    response: Response,
    body: MfaCode,
    user: Annotated[User, Depends(get_mfa_pending_user)],
    db: Session = Depends(get_db),
    browser_cookie: Annotated[str | None, Cookie(alias=browsers.COOKIE_NAME)] = None,
) -> TokenWithRecoveryCodes | JSONResponse:
    codes: list[str] = []
    try:
        codes = mfa.confirm_setup(db, user, body.code)
    except mfa.MfaAlreadyEnabled as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="O MFA já está cadastrado") from exc
    except mfa.MfaLocked:
        _deny_mfa(db, request, user, "mfa_locked", status.HTTP_429_TOO_MANY_REQUESTS)
    except mfa.InvalidMfaCode:
        _deny_mfa(db, request, user, "wrong_mfa_code", status.HTTP_401_UNAUTHORIZED)
    # O cadastro libera o navegador da conta que ainda não tem nenhum. Quem refez o autenticador
    # (celular perdido) num navegador novo continua precisando da liberação do admin.
    decision = browsers.check(db, user, browser_cookie, **_client_info(request))
    if not decision.allowed:
        return _browser_denied(db, request, user, decision, recovery_codes=codes)
    access_token = _start_session(db, request, response, user, decision.reason)
    _set_browser_cookie(response, decision.cookie)
    return TokenWithRecoveryCodes(
        access_token=access_token, token_type="bearer", recovery_codes=codes
    )


# Folgado de propósito: o access token só vive em memória, então cada recarga de página
# renova, e o financeiro inteiro pode sair pelo mesmo IP. O token é aleatório: não há o
# que adivinhar aqui.
@router.post("/token/refresh", response_model=Token)
@limiter.limit("60/minute")
def refresh_access_token(
    request: Request,
    response: Response,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
    db: Session = Depends(get_db),
) -> Token | JSONResponse:
    tokens = rotate_refresh_token(db, refresh_token) if refresh_token else None
    if not tokens:
        # JSONResponse, não HTTPException: o cookie morto precisa sair junto com o 401
        denied = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Sua sessão expirou. Entre de novo"},
        )
        _clear_refresh_cookie(denied)
        return denied
    access_token, new_refresh_token = tokens
    _set_refresh_cookie(response, new_refresh_token)
    return Token(access_token=access_token, token_type="bearer")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
    db: Session = Depends(get_db),
) -> None:
    if refresh_token:
        revoke_session(db, refresh_token)
    _clear_refresh_cookie(response)


def _sso_provider(name: str) -> sso.Provider:
    provider = sso.PROVIDERS.get(name)
    if provider is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Não encontrado")
    return provider


def _back_to_login(error: str) -> RedirectResponse:
    response = RedirectResponse(f"{FRONTEND_URL}/login?erro={error}", status_code=303)
    response.delete_cookie(SSO_STATE_COOKIE, path=SSO_COOKIE_PATH)
    return response


@router.get("/sso/{provider_name}/start")
@limiter.limit("20/minute")
def start_sso(request: Request, provider_name: str) -> RedirectResponse:
    provider = _sso_provider(provider_name)
    if not provider.configured:
        return _back_to_login("sso_indisponivel")
    authorization_url, state_cookie = sso.build_authorization(provider)
    response = RedirectResponse(authorization_url, status_code=303)
    # Lax, não Strict: o cookie precisa voltar junto com o redirecionamento vindo do provedor.
    response.set_cookie(
        SSO_STATE_COOKIE,
        state_cookie,
        max_age=int(sso.STATE_LIFETIME.total_seconds()),
        httponly=True,
        secure=REFRESH_COOKIE_SECURE,
        samesite="lax",
        path=SSO_COOKIE_PATH,
    )
    return response


@router.get("/sso/{provider_name}/callback")
@limiter.limit("20/minute")
def finish_sso(
    request: Request,
    provider_name: str,
    code: str | None = None,
    state: str | None = None,
    sso_state: Annotated[str | None, Cookie()] = None,
    db: Session = Depends(get_db),
    browser_cookie: Annotated[str | None, Cookie(alias=browsers.COOKIE_NAME)] = None,
) -> RedirectResponse:
    provider = _sso_provider(provider_name)
    try:
        identity = sso.complete_login(provider, code, state, sso_state)
    except sso.SsoError as exc:
        record_login_event(
            db, user_id=None, success=False, reason=f"sso_{exc.reason}", **_client_info(request)
        )
        return _back_to_login("sso_falhou")

    # Sem criação de conta: só entra quem já foi cadastrado no Financeiro.
    user = sso.find_account(db, provider, identity)
    if user is None or user.status != "active":
        record_login_event(
            db,
            user_id=user.id if user else None,
            success=False,
            reason="sso_no_account",
            **_client_info(request),
        )
        return _back_to_login("sso_conta")

    # O mesmo navegador liberado vale para quem entra pelo provedor.
    decision = browsers.check(db, user, browser_cookie, **_client_info(request))
    if not decision.allowed:
        record_login_event(
            db, user_id=user.id, success=False, reason=decision.reason, **_client_info(request)
        )
        denied = _back_to_login(f"navegador_{decision.status}")
        _set_browser_cookie(denied, decision.cookie)
        return denied

    record_login_event(
        db, user_id=user.id, success=True, reason=f"sso_{provider.name}", **_client_info(request)
    )
    _, refresh_token = issue_tokens(db, user.id, via_sso=True)
    response = RedirectResponse(f"{FRONTEND_URL}/", status_code=303)
    _set_refresh_cookie(response, refresh_token)
    response.delete_cookie(SSO_STATE_COOKIE, path=SSO_COOKIE_PATH)
    _set_browser_cookie(response, decision.cookie)
    return response


@router.get("/me", response_model=UserPublic)
def read_me(current_user: Annotated[User, Depends(get_current_user)]) -> User:
    return current_user


@router.post(
    "/me/tours",
    response_model=UserPublic,
    description="Marca um passeio como visto pela pessoa: ele não abre mais sozinho para ela.",
)
@limiter.limit("60/minute")
def mark_my_tour_seen(
    request: Request,
    body: TourSeenIn,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    try:
        return mark_tour_seen(db, current_user, body.tour)
    except TooManyTours as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Não foi possível guardar o passeio como visto.",
        ) from exc
