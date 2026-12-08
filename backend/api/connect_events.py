"""Webhook de eventos do P+ Connect (fase 2 da integração, spec integracao-com-o-connect).

O Connect chama `POST /integrations/v1/connect-events` com `X-Timestamp` e `X-Signature`
(`sha256=` + HMAC-SHA256 de `timestamp.corpo` com `CONNECT_WEBHOOK_SECRET`). A assinatura é
conferida sobre os bytes brutos, antes de ler o JSON; a janela é de 5 minutos. O aviso é guardado
uma vez por `eventId` e a resposta é 204 na hora: quem relê o Connect é a rodada em segundo plano
(`services/connect_events.py`). Sem login: só a assinatura prova que veio do Connect. Todo aviso,
aceito ou recusado, vira uma linha em `integration_call_logs` (fase 5), sem corpo.

4xx só para o que o Connect não deve repetir do mesmo jeito; erro nosso (banco fora do ar) é 5xx,
e o Connect tenta de novo.
"""

import contextlib
import hashlib
import hmac
import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.config import CONNECT_WEBHOOK_SECRET
from core.limiter import limiter
from db.connection import get_db
from services import connect_events, integration_calls

logger = logging.getLogger(__name__)

router = APIRouter(tags=["integracao"])
DbSession = Annotated[Session, Depends(get_db)]

WEBHOOK_ROUTE = "/integrations/v1/connect-events"
WINDOW_SECONDS = 300
BAD_SIGNATURE = "Assinatura inválida"
OUT_OF_WINDOW = "Evento fora da janela de tempo"
OUT_OF_CONTRACT = "O evento não segue o contrato do P+ Connect"


async def _raw_body(request: Request) -> bytes:
    return await request.body()


def _signed(secret: str, timestamp: str, body: bytes, signature: str) -> bool:
    if not secret:
        return False  # sem segredo configurado, nenhum aviso é aceito
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    # em bytes: com texto, um caractere fora do ASCII no cabeçalho dava 500 em vez de 401
    return hmac.compare_digest(f"sha256={digest.hexdigest()}".encode(), signature.encode())


def _in_window(timestamp: str) -> bool:
    try:
        return abs(time.time() - int(timestamp)) <= WINDOW_SECONDS
    except ValueError:
        return False


@router.post(
    WEBHOOK_ROUTE,
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    description="Aviso de evento do P+ Connect (webhook assinado). Guarda uma vez por eventId e "
    "responde 204; o Financeiro relê o Connect depois, fora da requisição",
)
@limiter.limit("600/minute")
def receive_connect_event(
    request: Request, db: DbSession, body: Annotated[bytes, Depends(_raw_body)]
) -> Response:
    started = time.monotonic()
    answer = status.HTTP_500_INTERNAL_SERVER_ERROR
    received: list[str] = []  # o eventId, só depois de a assinatura e o contrato baterem
    try:
        response = _receive(request, db, body, received)
        answer = response.status_code
        return response
    except HTTPException as exc:
        answer = exc.status_code
        raise
    except Exception:
        # erro nosso (o banco falhou no meio): a sessão volta antes de anotar o 500
        with contextlib.suppress(Exception):
            db.rollback()
        raise
    finally:
        _note(db, answer, started, received[0] if received else None)


def _note(db: Session, answer: int, started: float, event_id: str | None) -> None:
    """Anota o aviso em integration_call_logs (fase 5): rota, HTTP, duração e o eventId. Nunca o
    corpo nem os cabeçalhos. Falhar aqui não muda a resposta ao Connect."""
    try:
        call = integration_calls.Call(
            integration_calls.IN,
            "POST",
            WEBHOOK_ROUTE,
            answer,
            None,
            integration_calls.elapsed_ms(started),
            event_id,
        )
        integration_calls.add(db, call)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Não deu para registrar o aviso do Connect: %s", type(exc).__name__)


def _receive(request: Request, db: Session, body: bytes, received: list[str]) -> Response:
    timestamp = request.headers.get("X-Timestamp", "")
    if not _signed(CONNECT_WEBHOOK_SECRET, timestamp, body, request.headers.get("X-Signature", "")):
        # o Connect repete o 401 (a troca do segredo dá 401 por um tempo); sem cabeçalho no log
        logger.warning("Evento do Connect recusado: assinatura inválida")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, BAD_SIGNATURE)
    if not _in_window(timestamp):
        logger.warning("Evento do Connect recusado: fora da janela de tempo")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, OUT_OF_WINDOW)
    try:
        envelope = connect_events.parse(body)
    except connect_events.EventOutOfContract as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, OUT_OF_CONTRACT) from exc
    received.append(envelope.eventId)
    try:
        connect_events.store(db, [envelope], "webhook")
        db.commit()
    except IntegrityError:
        db.rollback()  # o feed ou outro reenvio gravou o mesmo aviso agora: já está guardado
    return Response(status_code=status.HTTP_204_NO_CONTENT)
