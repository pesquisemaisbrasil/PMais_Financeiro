import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, TypeVar

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from api.reauth import check_code, require_authenticator, require_code
from core import xlsx
from core.limiter import limiter
from core.permissions import ADMIN_ROLES, require_all_companies, require_finance, require_screen
from db.connection import get_db
from models.notification import Notification
from models.project_ref import ProjectRef
from models.user import User
from schemas.receipt import (
    BatchCreate,
    BatchDetail,
    BatchProgress,
    BatchSummary,
    ConfirmIn,
    ConfirmResult,
    DiscardIn,
    DivergenceItem,
    NotificationOut,
    PartResult,
    PaymentSheetIn,
    ProjectOut,
    ProjectSyncOut,
    ReceiptItem,
    ResolveDivergenceIn,
    ReversalIn,
    ReversalOut,
)
from services import batches, confirmation, connect_sync, payment_sheet, reversals
from services import payable as payable_service
from services.auth import get_current_user
from services.connect_gateway import (
    ConnectGateway,
    ConnectRateLimited,
    ConnectRefused,
    ConnectUnavailable,
    ConnectWritesOff,
    get_connect,
)

logger = logging.getLogger(__name__)

DIVERGENCIAS = require_screen("divergencias")
# os lotes do Connect juntam pessoas de várias empresas (ADR 0029)
ALL_COMPANIES = require_all_companies()

# comprovantes e baixa são do Contas a pagar
router = APIRouter(
    prefix="/projects/{project_id}/finance",
    tags=["comprovantes"],
    dependencies=[require_screen("contas-a-pagar"), ALL_COMPANIES],
)
# Fora de um projeto: escolher o projeto, trazer os do Connect e os avisos de quem está logado.
shared = APIRouter(tags=["comprovantes"])

T = TypeVar("T")

MAX_PART_BYTES = 25 * 1024 * 1024

NOT_FOUND = {
    batches.ProjectNotFound: "Projeto não encontrado",
    batches.BatchNotFound: "Envio de comprovantes não encontrado",
    batches.ReceiptNotFound: "Comprovante não encontrado",
    batches.PayableNotFound: "Lançamento não encontrado",
}
CONFIRMED = "Esse envio já foi confirmado e não pode mais ser alterado"
CONNECT_DOWN = "O P+ Connect não respondeu — tente de novo em alguns minutos"
WRITES_OFF = (
    "A baixa pelo P+ Connect ainda não está ligada: ela liga no dia da virada. "
    "Nenhum Pix foi baixado."
)
SHEET_OFF = (
    "A planilha de pagamento com a chave Pix ainda não está ligada: ela liga no dia da virada, "
    "junto com a baixa pelo P+ Connect."
)
KEYS_LIMIT = "Limite diário de consultas de chave Pix atingido — fale com o administrador"
NEEDS_AUTHENTICATOR = (
    "Para baixar a planilha com a chave Pix completa, cadastre o autenticador: ele pede o código "
    "de novo a cada planilha."
)
SHEET_REFUSED = "O P+ Connect recusou o pedido da planilha. Fale com o administrador."
REVERSAL_OFF = (
    "Desfazer baixa pelo P+ Connect ainda não está ligado: liga no dia da virada, junto com a "
    "baixa. Nada foi desfeito."
)
# regra provisória até a Q71 (Vivi): só admin desfaz baixa
ONLY_ADMIN_UNDO = "Só um administrador desfaz uma baixa"


def finance_user(user: Annotated[User, Depends(get_current_user)]) -> User:
    require_finance(user)
    return user


def undo_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    if user.role not in ADMIN_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, ONLY_ADMIN_UNDO)
    return user


DbSession = Annotated[Session, Depends(get_db)]
FinanceUser = Annotated[User, Depends(finance_user)]
UndoAdmin = Annotated[User, Depends(undo_admin)]
Connect = Annotated[ConnectGateway, Depends(get_connect)]


def _fail(db: Session, code: int, detail: str, exc: Exception) -> HTTPException:
    db.rollback()
    return HTTPException(code, detail)


def _handle(db: Session, action: Callable[[], T]) -> T:
    """Exceção de domínio vira resposta com mensagem em pt-BR; nada fica pela metade."""
    try:
        return action()
    except tuple(NOT_FOUND) as exc:
        raise _fail(db, status.HTTP_404_NOT_FOUND, NOT_FOUND[type(exc)], exc) from exc
    except batches.BatchAlreadyConfirmed as exc:
        raise _fail(db, status.HTTP_409_CONFLICT, CONFIRMED, exc) from exc
    except batches.PartsMissing as exc:
        raise _fail(
            db, status.HTTP_409_CONFLICT, "Ainda faltam partes do PDF para terminar de enviar", exc
        ) from exc
    except confirmation.ConfirmConflict as exc:
        raise _fail(
            db,
            status.HTTP_409_CONFLICT,
            "Outro envio acabou de pagar um desses Pix: confira o envio de novo",
            exc,
        ) from exc
    except payable_service.PayableConflict as exc:
        raise _fail(db, status.HTTP_409_CONFLICT, str(exc), exc) from exc
    except payable_service.PayableInvalid as exc:
        raise _fail(db, status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc), exc) from exc
    except batches.PartOutOfRange as exc:
        raise _fail(
            db, status.HTTP_422_UNPROCESSABLE_ENTITY, "Parte fora do intervalo deste envio", exc
        ) from exc
    except connect_sync.SyncConflict as exc:
        raise _fail(
            db,
            status.HTTP_409_CONFLICT,
            "Outra atualização dos projetos acabou de rodar: tente de novo",
            exc,
        ) from exc
    except ConnectWritesOff as exc:
        raise _fail(db, status.HTTP_409_CONFLICT, WRITES_OFF, exc) from exc
    except ConnectUnavailable as exc:
        raise _fail(db, status.HTTP_503_SERVICE_UNAVAILABLE, CONNECT_DOWN, exc) from exc


@router.post(
    "/receipt-batches",
    response_model=BatchProgress,
    status_code=status.HTTP_201_CREATED,
    description="Abre o envio de um PDF de comprovantes, que sobe em partes",
)
@limiter.limit("30/minute")
def open_batch(
    request: Request, project_id: int, data: BatchCreate, db: DbSession, user: FinanceUser
) -> dict[str, Any]:
    def action() -> dict[str, Any]:
        batch = batches.create_batch(db, project_id, data.parts, user.id, data.payableId)
        return batches.batch_progress(db, batch)

    return _handle(db, action)


@router.put(
    "/receipt-batches/{batch_id}/parts/{part_index}",
    response_model=PartResult,
    description="Lê uma parte do PDF em memória e descarta o arquivo; reenviar não duplica",
)
@limiter.limit("600/minute")
def upload_part(
    request: Request,
    project_id: int,
    batch_id: int,
    part_index: int,
    file: UploadFile,
    db: DbSession,
    connect: Connect,
    _: FinanceUser,
    page_offset: Annotated[int, Form(ge=0, le=100000)] = 0,
) -> Any:
    content = file.file.read(MAX_PART_BYTES + 1)
    if len(content) > MAX_PART_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "Parte grande demais — divida o PDF em partes menores",
        )

    def action() -> Any:
        batch = batches.get_batch(db, project_id, batch_id)
        return batches.process_part(db, connect, batch, part_index, page_offset, content)

    return _handle(db, action)


@router.get(
    "/receipt-batches",
    response_model=list[BatchSummary],
    description="Histórico de envios do projeto, com os fora do projeto e o total pago",
)
@limiter.limit("60/minute")
def list_batches(
    request: Request, project_id: int, db: DbSession, _: FinanceUser
) -> list[dict[str, Any]]:
    def action() -> list[dict[str, Any]]:
        batches.get_project(db, project_id)
        return batches.list_batches(db, project_id)

    return _handle(db, action)


@router.get(
    "/receipt-batches/{batch_id}",
    response_model=BatchDetail,
    description="Comprovantes do envio e a conferência, calculada na hora sem gravar nada",
)
@limiter.limit("120/minute")
def read_batch(
    request: Request,
    project_id: int,
    batch_id: int,
    db: DbSession,
    connect: Connect,
    _: FinanceUser,
) -> dict[str, Any]:
    def action() -> dict[str, Any]:
        batches.get_project(db, project_id)
        batch = batches.get_batch(db, project_id, batch_id)
        return batches.get_batch_detail(db, batch, connect)

    return _handle(db, action)


@router.patch(
    "/receipt-batches/{batch_id}/receipts/{receipt_id}",
    response_model=ReceiptItem,
    description="Descarta ou restaura um comprovante antes de confirmar o envio",
)
@limiter.limit("120/minute")
def discard_receipt(
    request: Request,
    project_id: int,
    batch_id: int,
    receipt_id: int,
    data: DiscardIn,
    db: DbSession,
    _: FinanceUser,
) -> dict[str, Any]:
    def action() -> dict[str, Any]:
        batch = batches.get_batch(db, project_id, batch_id)
        batches.set_receipt_discarded(db, batch, receipt_id, data.discarded)
        detail = batches.get_batch_detail(db, batch)
        return next(item for item in detail["receipts"] if item["id"] == receipt_id)

    return _handle(db, action)


@router.delete(
    "/receipt-batches/{batch_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    description="Cancela um envio que ainda não foi confirmado",
)
@limiter.limit("20/minute")
def cancel_batch(
    request: Request, project_id: int, batch_id: int, db: DbSession, _: FinanceUser
) -> Response:
    def action() -> None:
        batches.cancel_batch(db, batches.get_batch(db, project_id, batch_id))

    _handle(db, action)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/receipt-batches/{batch_id}/confirm",
    response_model=ConfirmResult,
    description="Confirma a baixa: só os comprovantes que batem viram pagamento",
)
@limiter.limit("20/minute")
def confirm_batch(
    request: Request,
    project_id: int,
    batch_id: int,
    data: ConfirmIn,
    db: DbSession,
    connect: Connect,
    user: FinanceUser,
) -> dict[str, object]:
    # Antes da virada (ADR 0031) a recusa vem antes do código do autenticador, que não é gasto à toa
    if not connect.writes_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, WRITES_OFF)
    check_code(db, user, data.code)

    def action() -> dict[str, object]:
        batches.get_project(db, project_id)
        batch = batches.get_batch(db, project_id, batch_id)
        return confirmation.confirm_batch(
            db, connect, batch, user, data.bankAccountId, data.paymentMethodId
        )

    return _handle(db, action)


@shared.post(
    "/payables/{payable_id}/payment-sheet",
    dependencies=[require_screen("contas-a-pagar"), ALL_COMPANIES],
    response_class=Response,
    responses={200: {"content": {xlsx.MEDIA_TYPE: {}}, "description": "A planilha .xlsx"}},
    description="A planilha de pagamento da conta Do Connect (.xlsx): uma linha por pessoa sem "
    "baixa, com a chave Pix completa pedida ao Connect na hora e nunca guardada. Pede o código "
    "do autenticador",
)
@limiter.limit("10/minute")
def download_payment_sheet(
    request: Request,
    payable_id: int,
    data: PaymentSheetIn,
    db: DbSession,
    connect: Connect,
    user: FinanceUser,
) -> Response:
    # Antes da virada a chave completa não sai (cada uma entra na trilha do titular no Connect)
    if not connect.writes_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, SHEET_OFF)
    # a chave completa pede o autenticador de novo (spec acesso-e-auditoria): a exceção da Q20,
    # de quem entrou por Google ou Microsoft sem ele, vale só para a baixa
    if user.mfaEnabledAt is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, NEEDS_AUTHENTICATOR)
    check_code(db, user, data.code)

    def action() -> tuple[str, bytes]:
        try:
            return payment_sheet.build(db, connect, payable_id, user)
        except ConnectRateLimited as exc:
            raise _fail(db, status.HTTP_429_TOO_MANY_REQUESTS, KEYS_LIMIT, exc) from exc
        except ConnectRefused as exc:
            logger.warning(
                "O Connect recusou a planilha da conta %s: %s (pedido %s)",
                payable_id,
                exc.code,
                exc.request_id,
            )
            raise _fail(db, status.HTTP_409_CONFLICT, SHEET_REFUSED, exc) from exc

    filename, content = _handle(db, action)
    return Response(
        content,
        media_type=xlsx.MEDIA_TYPE,
        # a planilha tem a chave completa: nada de guardar em cache no caminho
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


REVERSAL_RESULT = {
    reversals.APPLIED: "Baixa desfeita no P+ Connect: as entrevistas voltaram a ficar a pagar",
    reversals.PENDING: "Pedido gravado: o P+ Connect não respondeu, e o envio se repete sozinho",
    reversals.SENT: "Pedido enviado: esperando o P+ Connect confirmar",
}


@shared.post(
    "/finance/payments/{payment_ref}/reversal",
    dependencies=[require_screen("contas-a-pagar"), ALL_COMPANIES],
    response_model=ReversalOut,
    description="Desfaz no P+ Connect uma baixa que ele aplicou (fase 4). Só admin, com o código "
    "do autenticador (sem ele, 403), conferido depois das recusas. Quando o Connect desfaz, a "
    "baixa da conta vira estorno ou Pix devolvido",
)
@limiter.limit("10/minute")
def undo_payment(
    request: Request,
    payment_ref: str,
    data: ReversalIn,
    db: DbSession,
    connect: Connect,
    user: UndoAdmin,
) -> dict[str, str]:
    # antes da virada, recusa antes de gastar o código do autenticador
    if not connect.writes_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, REVERSAL_OFF)
    # o autenticador é obrigatório: a exceção da Q20 vale só para a própria baixa
    require_authenticator(user)
    order = reversals.ReversalData(data.reason, data.note, data.reversedOn)

    def checked() -> None:
        try:
            reversals.check_request(db, payment_ref, order)
        except reversals.ReversalNotFound as exc:
            raise _fail(db, status.HTTP_404_NOT_FOUND, "Baixa não encontrada", exc) from exc
        db.rollback()

    _handle(db, checked)  # o dado errado é recusado antes de gastar o código
    require_code(db, user, data.code)

    def action() -> int:
        try:
            reversal = reversals.request_reversal(db, payment_ref, order, user)
        except reversals.ReversalNotFound as exc:
            raise _fail(db, status.HTTP_404_NOT_FOUND, "Baixa não encontrada", exc) from exc
        db.commit()
        return int(reversal.id)

    reversal_id = _handle(db, action)
    try:
        reversals.dispatch(db, connect, [reversal_id])
    except Exception:  # o pedido já está gravado: a próxima rodada reenvia
        logger.exception("Falha ao enviar o pedido para desfazer a baixa %s", reversal_id)
        db.rollback()
    saved = db.get(reversals.PaymentReversal, reversal_id)
    assert saved is not None
    if saved.lastError == reversals.CLOSED_LATER:
        return {"status": reversals.CLOSED_LATER, "message": reversals.CLOSED_LATER_TEXT}
    if saved.status == reversals.REFUSED:
        return {"status": saved.status, "message": reversals.refusal_message(saved.lastError)}
    return {"status": saved.status, "message": REVERSAL_RESULT[saved.status]}


@router.get(
    "/divergences",
    response_model=list[DivergenceItem],
    description="Baixas que o Connect recusou e diferenças da conferência diária com o Connect, "
    "para decisão humana",
)
@limiter.limit("60/minute")
def list_divergences(
    request: Request, project_id: int, db: DbSession, _: FinanceUser
) -> list[dict[str, object]]:
    def action() -> list[dict[str, object]]:
        batches.get_project(db, project_id)
        return confirmation.divergences(db, project_id)

    return _handle(db, action)


@shared.get(
    "/finance/divergences",
    dependencies=[DIVERGENCIAS, ALL_COMPANIES],
    response_model=list[DivergenceItem],
    description="Baixas que o Connect recusou e diferenças da conferência diária com o Connect, "
    "de todos os projetos, as mais novas primeiro",
)
@limiter.limit("60/minute")
def all_divergences(request: Request, db: DbSession, _: FinanceUser) -> list[dict[str, object]]:
    return confirmation.divergences(db)


@shared.post(
    "/finance/divergences/{payment_ref}/resolve",
    dependencies=[DIVERGENCIAS, ALL_COMPANIES],
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    description="Marca a baixa recusada ou a diferença da conferência como resolvida, com o que "
    "foi feito. Só registra: o pagamento, a reserva das entrevistas e o espelho não mudam",
)
@limiter.limit("30/minute")
def resolve_divergence(
    request: Request,
    payment_ref: str,
    body: ResolveDivergenceIn,
    db: DbSession,
    user: FinanceUser,
) -> Response:
    try:
        confirmation.resolve_divergence(db, payment_ref, body.note, user)
    except confirmation.DivergenceNotFound as exc:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Divergência não encontrada") from exc
    except payable_service.PayableConflict as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except payable_service.PayableInvalid as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _projects(db: Session) -> list[dict[str, Any]]:
    rows = db.query(ProjectRef).order_by(ProjectRef.title).all()
    return [{"id": r.id, "connectProjectId": r.connect_project_id, "title": r.title} for r in rows]


@shared.get(
    "/finance/projects",
    dependencies=[ALL_COMPANIES],
    response_model=list[ProjectOut],
    description="Projetos do Connect já espelhados, para escolher onde enviar o PDF",
)
@limiter.limit("120/minute")
def list_projects(request: Request, db: DbSession, _: FinanceUser) -> list[dict[str, Any]]:
    return _projects(db)


@shared.post(
    "/finance/connect/sync",
    dependencies=[ALL_COMPANIES],
    response_model=list[ProjectOut],
    description="Traz os projetos do Connect: o espelho e os projetos de Cadastros, que chegam "
    "sem empresa (ADR 0031)",
)
@limiter.limit("10/minute")
def sync_projects(
    request: Request, db: DbSession, connect: Connect, _: FinanceUser
) -> list[dict[str, Any]]:
    _handle(db, lambda: connect_sync.sync_projects(db, connect))
    return _projects(db)


@shared.post(
    "/finance/connect/projects/sync",
    # grava em Cadastros: quem tem a tela bloqueada não cria projeto por aqui (revisão de 02/12)
    dependencies=[ALL_COMPANIES, require_screen("cadastros")],
    response_model=ProjectSyncOut,
    description="Traz os projetos do Connect: o espelho e os projetos de Cadastros, que chegam "
    "sem empresa (ADR 0031)",
)
@limiter.limit("10/minute")
def sync_connect_projects(
    request: Request, db: DbSession, connect: Connect, _: FinanceUser
) -> dict[str, int]:
    done = _handle(db, lambda: connect_sync.sync_projects(db, connect))
    return {
        "read": done.read,
        "created": done.created,
        "updated": done.updated,
        "clashes": done.clashes,
        "mirror": done.mirror,
    }


@shared.get(
    "/notifications",
    response_model=list[NotificationOut],
    description="Avisos de quem está logado, os mais novos primeiro",
)
@limiter.limit("120/minute")
def list_notifications(request: Request, db: DbSession, user: FinanceUser) -> list[Notification]:
    return (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.id.desc())
        .limit(50)
        .all()
    )


@shared.post(
    "/notifications/{notification_id}/read",
    status_code=status.HTTP_204_NO_CONTENT,
    description="Marca um aviso como lido",
)
@limiter.limit("120/minute")
def read_notification(
    request: Request, notification_id: int, db: DbSession, user: FinanceUser
) -> Response:
    row = (
        db.query(Notification)
        .filter(Notification.id == notification_id, Notification.user_id == user.id)
        .first()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aviso não encontrado")
    if row.readAt is None:
        row.readAt = datetime.now(UTC)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
