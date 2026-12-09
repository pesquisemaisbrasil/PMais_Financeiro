"""Conferência do Connect: aprovar os lançamentos da folha antes de Contas a pagar.

Reunião com o financeiro de 03/12 (`services/connect_review.py`).
"""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from core.limiter import limiter
from core.permissions import (
    REVIEW_NEEDS_ALL_COMPANIES,
    require_all_companies,
    require_finance,
    require_screen,
)
from db.connection import get_db
from models.user import User
from schemas.connect_review import ApproveIn, ApproveOut, ReviewDetail, ReviewList
from services import connect_review
from services.auth import get_current_user
from services.connect_gateway import ConnectGateway, ConnectUnavailable, get_connect

# a conferência junta projetos de todas as empresas, como os comprovantes do Connect (ADR 0029)
router = APIRouter(
    prefix="/connect-review",
    tags=["conferencia-do-connect"],
    dependencies=[
        require_screen("conferencia-connect"),
        require_all_companies(REVIEW_NEEDS_ALL_COMPANIES),
    ],
)


def finance_user(user: Annotated[User, Depends(get_current_user)]) -> User:
    require_finance(user)
    return user


DbSession = Annotated[Session, Depends(get_db)]
FinanceUser = Annotated[User, Depends(finance_user)]
Connect = Annotated[ConnectGateway, Depends(get_connect)]


def _fail(db: Session, code: int, detail: str) -> HTTPException:
    db.rollback()
    return HTTPException(code, detail)


@router.get(
    "",
    response_model=ReviewList,
    description=(
        "Os lançamentos da folha do Connect esperando aprovação, por projeto e vencimento. Com a "
        "folha desligada, ready=false e nada na lista"
    ),
)
@limiter.limit("60/minute")
def list_pending(request: Request, db: DbSession, _: FinanceUser) -> dict[str, Any]:
    return connect_review.list_pending(db, connect_review.launched_from())


@router.get(
    "/{connect_project_id}/{due_on}",
    response_model=ReviewDetail,
    description=(
        "O lançamento com as pessoas, a nota de cada uma e a supervisão do projeto, lidas do "
        "Connect na hora e sem guardar. 409 se o projeto deixou de estar pronto para a folha"
    ),
)
@limiter.limit("60/minute")
def read_one(
    request: Request,
    connect_project_id: int,
    due_on: date,
    db: DbSession,
    connect: Connect,
    _: FinanceUser,
) -> dict[str, Any]:
    try:
        return connect_review.detail(
            db, connect, connect_project_id, due_on, connect_review.launched_from()
        )
    except connect_review.ReviewNotFound as exc:
        raise _fail(db, status.HTTP_404_NOT_FOUND, connect_review.NOT_FOUND) from exc
    except connect_review.ReviewConflict as exc:
        raise _fail(db, status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post(
    "/{connect_project_id}/{due_on}/approve",
    response_model=ApproveOut,
    description=(
        "Aprova o lançamento inteiro: ele entra (ou muda) na conta Do Connect, com quem aprovou no "
        "histórico. 409 se mudou desde que foi aberto"
    ),
)
@limiter.limit("30/minute")
def approve(
    request: Request,
    connect_project_id: int,
    due_on: date,
    data: ApproveIn,
    db: DbSession,
    connect: Connect,
    user: FinanceUser,
) -> dict[str, Any]:
    try:
        return connect_review.approve(
            db,
            connect,
            connect_project_id,
            due_on,
            data.fingerprint,
            user,
            connect_review.launched_from(),
        )
    except connect_review.ReviewNotFound as exc:
        raise _fail(db, status.HTTP_404_NOT_FOUND, connect_review.NOT_FOUND) from exc
    except connect_review.ReviewConflict as exc:
        raise _fail(db, status.HTTP_409_CONFLICT, str(exc)) from exc
    except ConnectUnavailable as exc:
        raise _fail(db, status.HTTP_503_SERVICE_UNAVAILABLE, connect_review.CONNECT_DOWN) from exc
