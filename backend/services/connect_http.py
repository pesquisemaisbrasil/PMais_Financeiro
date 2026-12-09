"""Cliente HTTP do P+ Connect (API `/integrations/v1`). O contrato é o `contrato-api.md` do Connect
e os exemplos de `contract/v1/` (cópia em `tests/contract/v1/`); os modelos estão em
`schemas/connect_contract.py`, e toda resposta é lida por eles.

Leitura: o token de serviço (`POST /oauth/token`, client_credentials), projetos, orçamento, itens a
pagar, saldo, adiantamentos, situação fiscal, entrevistadores e o feed `GET /events`. Consulta
por POST sem efeito: `pix-key-matches` (de quem é a chave) e `interviewers/payment-data` (chave
completa, só em memória). Escrita: `POST /payments` com `Idempotency-Key`, a consulta
`GET /payments/{ref}` e o cancelamento (`reversal`).

Regras: HTTPS, ou `http://` só na rede Docker interna (`connect-prod-api`, `connect-dev-api`);
timeout em toda chamada; `X-Request-Id` em toda chamada da API; segredo, token, corpo e chave Pix
nunca em log. Só leitura (e a consulta por POST) repete sozinha, e só em 429, 5xx e falha de rede
(respeitando `Retry-After`). **Escrita nunca repete sozinha**: se a resposta não voltou
(`ConnectTimeout`), o pedido pode ter sido aplicado, e quem chama confere em `GET /payments/{ref}`.
Com `writes_enabled=False` (o padrão: só a API liga, na virada), baixa, cancelamento e chave
completa nem saem daqui. Com `on_call`, cada tentativa vira uma linha em `integration_call_logs`
(fase 5, `services/integration_calls.py`): rota sem ids, HTTP, duração e `X-Request-Id`.
"""

import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from datetime import time as day_start
from decimal import Decimal
from typing import Any, TypeVar
from urllib.parse import quote, urlsplit

import requests
from pydantic import BaseModel, ValidationError

from schemas.connect_contract import (
    AdvancesAnswer,
    BalanceRow,
    BalancesAnswer,
    BudgetAnswer,
    ErrorAnswer,
    EventsPage,
    FiscalStatusAnswer,
    InterviewersPage,
    KeyMatchesAnswer,
    KeyMatchesBody,
    PayableRow,
    PaymentAnswer,
    PaymentBody,
    PaymentDataAnswer,
    PaymentDataBody,
    PaymentSheetBody,
    PaymentSheetPixAnswer,
    ProjectDetail,
    ProjectRow,
    ProjectTeam,
    ReversalAnswer,
    ReversalBody,
    TokenAnswer,
)
from services.connect_gateway import (
    ConnectAdvance,
    ConnectBadAnswer,
    ConnectPayable,
    ConnectProject,
    ConnectRateLimited,
    ConnectRefused,
    ConnectTimeout,
    ConnectUnavailable,
    ConnectWritesOff,
    KeyMatch,
    PaymentApplied,
    PaymentData,
    PaymentOrder,
    PaymentReversed,
    SheetPerson,
)
from services.integration_calls import OUT, Call, elapsed_ms, failure_of, route_template

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
ATTEMPTS = 3
MAX_RETRY_WAIT = 5.0
PAGE_SIZE = 500
MAX_PAGES = 1000
MATCH_BATCH = 500  # chaves por chamada em `pix-key-matches`
MAX_PIX_KEY = 140  # o maior `pixKey` que o contrato aceita
PAYMENT_DATA_BATCH = 200  # pessoas por chamada em `payment-data`
# Renova o token antes de vencer, para a chamada não sair com ele no limite (guia do Connect: 60 s).
TOKEN_MARGIN_SECONDS = 60
# Em produção, `http://` só para a API do Connect na rede Docker interna (`--internal`, só as duas
# APIs nela, o tráfego não sai da máquina). Qualquer outro endereço exige `https://`.
INTERNAL_HOSTS = frozenset({"connect-prod-api", "connect-dev-api"})

Model = TypeVar("Model", bound=BaseModel)


def allowed_base_url(base_url: str, *, production: bool) -> bool:
    """`https://` sempre; `http://` fora de produção, ou em produção só na rede interna."""
    parts = urlsplit(base_url)
    if parts.scheme == "https":
        return True
    if parts.scheme != "http":
        return False
    return not production or (parts.hostname or "") in INTERNAL_HOSTS


def new_request_id() -> str:
    """O `X-Request-Id` de uma chamada: o Connect o devolve e grava no log dele."""
    return str(uuid.uuid4())


def _midnight(day: date) -> datetime:
    return datetime.combine(day, day_start.min, tzinfo=UTC)


def _retry_after(response: requests.Response, fallback: float) -> float:
    """O `Retry-After` em segundos; uma data HTTP ou lixo vira a espera padrão, nunca um erro."""
    try:
        return max(0.0, float(response.headers.get("Retry-After", fallback)))
    except (TypeError, ValueError):
        return fallback


def _object(response: requests.Response, error: Exception) -> dict[str, Any]:
    """O corpo JSON de um 200. Um proxy que devolve HTML não pode escapar como `ValueError`."""
    try:
        body = response.json()
    except ValueError as exc:
        raise error from exc
    if not isinstance(body, dict):
        raise error
    return body


def _where(exc: ValidationError) -> str:
    """Onde a resposta saiu do contrato: só o caminho do campo, nunca o valor."""
    errors = exc.errors()
    return ".".join(str(part) for part in errors[0]["loc"]) if errors else "resposta"


def _read(model: type[Model], body: Any, *, write: bool = False) -> Model:
    """Lê a resposta pelo modelo do contrato. Fora do contrato numa escrita vira `ConnectBadAnswer`
    (a baixa pode ter sido aplicada); numa leitura, "fora do ar". `from None`: a mensagem do
    Pydantic traz o valor recebido (nome, chave), e ela nunca pode ir parar num log."""
    try:
        return model.model_validate(body)
    except ValidationError as exc:
        where = _where(exc)
        if write:
            raise ConnectBadAnswer(where) from None
        logger.error("Resposta do Connect fora do contrato (%s em %s)", where, model.__name__)
        raise ConnectUnavailable(where) from None


def _body(model: type[Model], **fields: Any) -> dict[str, Any]:
    """Monta o pedido pelo modelo do contrato. O que o Connect recusaria por formato (422
    `validation_error`) é recusado aqui, antes de sair, sem levar o valor junto."""
    try:
        return model(**fields).model_dump(mode="json", exclude_none=True)
    except ValidationError:
        raise ConnectRefused("validation_error") from None


def _refusal(response: Any, request_id: str) -> ConnectRefused:
    """A recusa do Connect com o `code` dele (`already_paid`...); sem ele, o número do HTTP. O
    `request_id` é o que o Connect devolveu ou, sem ele, o `X-Request-Id` que nós mandamos."""
    try:
        error = ErrorAnswer.model_validate(response.json())
        code, answered = error.code, error.requestId
    except (ValueError, ValidationError):
        code, answered = f"http_{response.status_code}", None
    refused = ConnectRefused(code, request_id=answered or request_id)
    # só o código e o id: o corpo pode ecoar o que foi enviado
    logger.warning("O Connect recusou (%s, pedido %s)", refused.code, refused.request_id)
    return refused


def _money(value: Decimal) -> Decimal:
    """Dinheiro com duas casas: o Connect compara texto com 2 casas (`"80.00"`)."""
    return Decimal(value).quantize(Decimal("0.01"))


def _payables(rows: list[PayableRow]) -> list[ConnectPayable]:
    payables = []
    for p in rows:
        if p.amount is None:
            continue  # sem valor não há o que pagar
        payables.append(
            ConnectPayable(
                interview_id=p.interviewId,
                interviewer_id=p.interviewerId,
                project_id=p.projectId,
                amount=p.amount,
                launched_at=_midnight(p.launchedOn),
                due_on=p.dueOn or p.launchedOn,
                status=p.status,
                paid_on=p.paidOn,
                updated_at=p.updatedAt,
                advance_covered=p.advanceCovered,
            )
        )
    return payables


def _applied(answer: PaymentAnswer) -> PaymentApplied:
    return PaymentApplied(
        answer.paymentRef,
        list(answer.interviewIds),
        answer.appliedAt,
        list(answer.advanceIds),
        status=answer.status,
        reversed_at=answer.reversedAt,
    )


class HttpConnect:
    def __init__(
        self,
        base_url: str,
        client_id: str,
        client_secret: str,
        *,
        production: bool = False,
        session: Any = None,
        scope: str | None = None,
        writes_enabled: bool = False,
        on_call: Callable[[Call], None] | None = None,
    ) -> None:
        if not allowed_base_url(base_url, production=production):
            raise ValueError(
                "Em produção a URL do Connect precisa ser HTTPS, ou http:// na rede interna "
                f"({', '.join(sorted(INTERNAL_HOSTS))})"
            )
        self.base_url = base_url.rstrip("/")
        self._credentials = (client_id, client_secret)
        # um token só com estes escopos (o teste do dev prova que o Connect recusa o que falta)
        self._scope = scope
        self._session = session or requests.Session()
        self._token: str | None = None
        self._granted_scope: str | None = None
        self._expires_at = 0.0
        # o laço em segundo plano e as requisições dividem o mesmo token
        self._token_lock = threading.Lock()
        # Antes da virada: baixa, cancelamento e chave completa ficam travados (ADR 0031)
        self.writes_enabled = writes_enabled
        # o registro das chamadas (fase 5): a API passa `integration_calls.enqueue`, que só põe
        # na fila (roda até com a trava do token presa)
        self._on_call = on_call

    # ---- Token e pedido ----

    def _request(
        self, method: str, path: str, request_id: str | None, attempt: int, **kwargs: Any
    ) -> Any:
        """Uma tentativa ao Connect. Com `on_call`, anota a rota sem ids, o HTTP (ou o tipo da
        falha), a duração e o `X-Request-Id`; nunca o corpo, os parâmetros ou os cabeçalhos."""
        started = time.monotonic()
        status: int | None = None
        failure: str | None = None
        try:
            response = self._session.request(
                method, f"{self.base_url}{path}", timeout=TIMEOUT_SECONDS, **kwargs
            )
            status = response.status_code
            return response
        except requests.RequestException as exc:
            failure = failure_of(exc)
            raise
        finally:
            if self._on_call is not None:
                call = Call(
                    OUT,
                    method,
                    route_template(path),
                    status,
                    failure,
                    elapsed_ms(started),
                    request_id,
                    attempt,
                )
                try:
                    self._on_call(call)
                except Exception as exc:  # o registro nunca derruba a chamada
                    logger.warning("Registro da chamada ao Connect falhou: %s", type(exc).__name__)

    def _fetch_token(self) -> None:
        try:
            response = self._request(
                "POST",
                "/oauth/token",
                None,
                1,
                auth=self._credentials,
                data={
                    "grant_type": "client_credentials",
                    **({"scope": self._scope} if self._scope else {}),
                },
            )
        except requests.RequestException as exc:
            raise ConnectUnavailable from exc
        if response.status_code != 200:
            # só o código do erro: nunca o corpo, que pode ecoar o que foi enviado
            logger.error("O Connect recusou o token de serviço (HTTP %s)", response.status_code)
            raise ConnectUnavailable
        answer = _read(TokenAnswer, _object(response, ConnectUnavailable()))
        self._token = answer.access_token
        self._granted_scope = answer.scope
        self._expires_at = time.monotonic() + answer.expires_in - TOKEN_MARGIN_SECONDS

    def _bearer(self) -> str:
        with self._token_lock:
            if self._token is None or time.monotonic() >= self._expires_at:
                self._fetch_token()
            return f"Bearer {self._token}"

    def token_scope(self) -> str | None:
        """Pede o token (se ainda não tem) e devolve os escopos que o Connect deu."""
        self._bearer()
        return self._granted_scope

    def _drop_token(self) -> None:
        with self._token_lock:
            self._token = None

    def _get(self, path: str, params: dict[str, Any], *, not_found: bool = False) -> dict[str, Any]:
        """`not_found=True`: 404 levanta `ConnectRefused("not_found")` em vez de "fora do ar"."""
        refreshed = False
        request_id = new_request_id()
        for attempt in range(1, ATTEMPTS + 1):
            try:
                response = self._request(
                    "GET",
                    f"/integrations/v1{path}",
                    request_id,
                    attempt,
                    headers={"Authorization": self._bearer(), "X-Request-Id": request_id},
                    params=params,
                )
            except requests.RequestException as exc:
                if attempt == ATTEMPTS:
                    raise ConnectUnavailable from exc
                time.sleep(min(2.0**attempt * 0.25, MAX_RETRY_WAIT))
                continue
            if response.status_code == 200:
                return _object(response, ConnectUnavailable())
            if response.status_code == 401 and not refreshed:
                # token vencido ou revogado: pega outro uma vez e repete
                refreshed = True
                self._drop_token()
                continue
            if response.status_code in (429, 500, 502, 503, 504) and attempt < ATTEMPTS:
                time.sleep(min(_retry_after(response, 2.0**attempt * 0.25), MAX_RETRY_WAIT))
                continue
            if response.status_code == 404 and not_found:
                raise ConnectRefused("not_found", request_id=request_id)
            logger.error(
                "O Connect respondeu HTTP %s em GET %s (pedido %s)",
                response.status_code,
                path,
                request_id,
            )
            raise ConnectUnavailable
        raise ConnectUnavailable

    def _post(
        self,
        path: str,
        body: dict[str, Any],
        *,
        idempotency_key: str | None = None,
        replayable: bool = False,
    ) -> dict[str, Any]:
        """POST com corpo JSON. `replayable=True` (consulta sem efeito) repete como a leitura;
        escrita nunca repete sozinha, porque o pedido pode já ter sido aplicado. Recusa do Connect
        (400, 403, 404, 409, 422) vira `ConnectRefused` com o `code` dele; nunca se loga o corpo."""
        request_id = new_request_id()
        extra = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
        attempts = ATTEMPTS if replayable else 1
        refreshed = False
        attempt = 0
        sent = 0  # tentativas que saíram, contando a repetida depois do 401 (vai no registro)
        while attempt < attempts:
            attempt += 1
            sent += 1
            headers = {"Authorization": self._bearer(), "X-Request-Id": request_id, **extra}
            try:
                response = self._request(
                    "POST",
                    f"/integrations/v1{path}",
                    request_id,
                    sent,
                    headers=headers,
                    json=body,
                )
            except requests.ConnectTimeout as exc:
                raise ConnectUnavailable from exc  # nem chegou a conectar: nada foi aplicado
            except requests.RequestException as exc:
                if replayable:
                    if attempt >= attempts:
                        raise ConnectUnavailable from exc
                    time.sleep(min(2.0**attempt * 0.25, MAX_RETRY_WAIT))
                    continue
                raise ConnectTimeout from exc  # o pedido pode ter saído
            status = response.status_code
            if status in (200, 201):
                # escrita com resposta ilegível: o pedido pode ter sido aplicado
                error = ConnectUnavailable() if replayable else ConnectBadAnswer()
                return _object(response, error)
            if status == 401 and not refreshed:
                # token vencido ou revogado: o pedido não foi processado, então vale repetir uma vez
                refreshed = True
                self._drop_token()
                attempt -= 1
                continue
            if status in (400, 403, 404, 409, 422):
                raise _refusal(response, request_id)
            logger.error(
                "O Connect respondeu HTTP %s em POST %s (pedido %s)", status, path, request_id
            )
            if replayable and status in (429, 500, 502, 503, 504) and attempt < attempts:
                time.sleep(min(_retry_after(response, 2.0**attempt * 0.25), MAX_RETRY_WAIT))
                continue
            if not replayable and status in (500, 502, 504):
                raise ConnectTimeout  # pode ter aplicado: confira em GET /payments/{ref}
            if status == 429:
                raise ConnectRateLimited  # na chave completa: o teto do dia ou o de 30/min
            raise ConnectUnavailable
        raise ConnectUnavailable

    def _pages(self, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Segue o cursor até ele vir nulo (a resposta pode vir curta ou vazia com cursor)."""
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            query = {**params, "limit": PAGE_SIZE, **({"cursor": cursor} if cursor else {})}
            body = self._get(path, query)
            page = body.get("items")
            if not isinstance(page, list):
                raise ConnectUnavailable
            items.extend(page)
            cursor = body.get("nextCursor")
            if not cursor:
                return items
        # um cursor que nunca acaba prenderia a requisição e encheria a memória
        raise ConnectUnavailable

    def _writes(self) -> None:
        if not self.writes_enabled:
            raise ConnectWritesOff

    # ---- Leitura, pelo contrato ----

    def project_rows(self, updated_since: datetime | None = None) -> list[ProjectRow]:
        """`GET /projects`, todas as páginas; com `updated_since`, só os que mudaram desde então."""
        params = {"updatedSince": updated_since.isoformat()} if updated_since else {}
        return [_read(ProjectRow, p) for p in self._pages("/projects", params)]

    def payable_rows(self, connect_project_id: int, **filters: Any) -> list[PayableRow]:
        """`GET /payables` do projeto (filtros do contrato: `interviewerId`, `status`,
        `updatedSince`...), seguindo o cursor até o fim."""
        params = {"projectId": connect_project_id, **filters}
        return [_read(PayableRow, p) for p in self._pages("/payables", params)]

    def project_budget(self, connect_project_id: int) -> BudgetAnswer:
        """`GET /projects/{id}/budget`."""
        return _read(BudgetAnswer, self._get(f"/projects/{connect_project_id}/budget", {}))

    def project_balances(self, connect_project_id: int) -> BalancesAnswer:
        """`GET /projects/{id}/balances`: saldo por pessoa (só ids e valores)."""
        return _read(BalancesAnswer, self._get(f"/projects/{connect_project_id}/balances", {}))

    def project_advances(self, connect_project_id: int) -> AdvancesAnswer:
        """`GET /projects/{id}/advances`: adiantamentos do projeto (sem paginação)."""
        return _read(AdvancesAnswer, self._get(f"/projects/{connect_project_id}/advances", {}))

    def fiscal_status(self, connect_project_id: int) -> FiscalStatusAnswer:
        """`GET /projects/{id}/fiscal-status`: modelo fiscal e situação da nota, sem nome."""
        path = f"/projects/{connect_project_id}/fiscal-status"
        return _read(FiscalStatusAnswer, self._get(path, {}))

    def project_team(self, connect_project_id: int) -> ProjectTeam | None:
        """`GET /projects/{id}` (contrato 4.1.2): só a equipe, para a Conferência do Connect. O
        projeto que o Connect não conhece mais (404) fica sem equipe, sem "fora do ar"."""
        try:
            body = self._get(f"/projects/{connect_project_id}", {}, not_found=True)
        except ConnectRefused as exc:
            if exc.code == "not_found":
                return None
            raise
        return _read(ProjectDetail, body).team

    def list_advances(self, connect_project_id: int) -> list[ConnectAdvance]:
        answer = self.project_advances(connect_project_id)
        return [
            ConnectAdvance(
                advance_id=a.advanceId,
                interviewer_id=a.interviewerId,
                project_id=answer.projectId,
                amount=a.amount,
                # como na entrevista: o dia do Connect fica como meia-noite UTC no espelho
                launched_at=_midnight(a.launchedOn),
                due_on=a.dueOn or a.launchedOn,
                status=a.status,
                paid_on=a.paidOn,
                updated_at=a.updatedAt,
            )
            for a in answer.items
        ]

    def balances(self, connect_project_id: int) -> list[BalanceRow]:
        return self.project_balances(connect_project_id).items

    def events_page(self, after: int = 0, limit: int = 500) -> EventsPage:
        """`GET /events`: os eventos do webhook, em ordem de `seq`. Só traz eventos com 5 s ou
        mais. O evento é só um aviso, sem dado pessoal."""
        return _read(EventsPage, self._get("/events", {"after": after, "limit": limit}))

    # ---- O que o resto do Financeiro usa ----

    def list_projects(self, updated_since: datetime | None = None) -> list[ConnectProject]:
        return [
            ConnectProject(
                p.projectId,
                p.title,
                p.paymentTermDays,
                p.updatedAt,
                code=p.code,
                roc=p.roc,
                status=p.status,
                client_code=p.client.code if p.client else None,
                client_name=p.client.name if p.client else None,
                start_date=p.startDate,
                finish_date=p.finishDate,
                value_per_interview=p.valuePerInterview,
                budget=p.budget,
            )
            for p in self.project_rows(updated_since)
        ]

    def list_payables(
        self, connect_project_id: int, interviewer_ids: list[int]
    ) -> list[ConnectPayable]:
        payables = []
        for interviewer_id in interviewer_ids:
            payables.extend(
                _payables(self.payable_rows(connect_project_id, interviewerId=interviewer_id))
            )
        return payables

    def list_project_payables(
        self,
        connect_project_id: int,
        status: str | None = "to_pay",
        updated_since: datetime | None = None,
    ) -> list[ConnectPayable]:
        """`GET /payables` do projeto inteiro, de todas as pessoas; `status=None` traz todas as
        situações e `updated_since`, só o que mudou desde então."""
        filters: dict[str, Any] = {}
        if status is not None:
            filters["status"] = status
        if updated_since is not None:
            filters["updatedSince"] = updated_since.isoformat()
        return _payables(self.payable_rows(connect_project_id, **filters))

    def interviewer_names(self, interviewer_ids: list[int]) -> dict[int, str]:
        if not interviewer_ids:
            return {}
        body = self._get("/interviewers", {"ids": ",".join(str(i) for i in interviewer_ids)})
        return {i.interviewerId: i.displayName for i in _read(InterviewersPage, body).items}

    def events(self, after: int = 0, limit: int = 500) -> tuple[list[dict[str, Any]], str | None]:
        """O feed como dicionários (o teste do dev os mostra), já conferido pelo contrato."""
        body = self._get("/events", {"after": after, "limit": limit})
        page = _read(EventsPage, body)
        return list(body["items"]), page.nextCursor

    # ---- Consulta por POST, sem efeito ----

    def match_pix_keys(self, connect_project_id: int, keys: dict[str, str]) -> dict[str, KeyMatch]:
        """`POST /pix-key-matches`: de quem é cada chave (já normalizada) e se a pessoa está no
        projeto. Se o Connect deixar uma chave sem resposta, nada é classificado: fora do ar."""
        # Chave mais longa que o contrato aceita (140) é leitura ruim do PDF: ninguém tem essa
        # chave, e ela nem sai daqui (o erro de formato levaria um pedaço dela para o log).
        found: dict[str, KeyMatch] = {
            ref: KeyMatch(None, False) for ref, key in keys.items() if len(key) > MAX_PIX_KEY
        }
        refs = [ref for ref in keys if ref not in found]
        for start in range(0, len(refs), MATCH_BATCH):
            chunk = refs[start : start + MATCH_BATCH]
            body = _body(
                KeyMatchesBody,
                projectId=connect_project_id,
                keys=[{"ref": ref, "pixKey": keys[ref]} for ref in chunk],
            )
            answer = _read(KeyMatchesAnswer, self._post("/pix-key-matches", body, replayable=True))
            matches = {m.ref: KeyMatch(m.interviewerId, m.inProject) for m in answer.matches}
            if set(matches) != set(chunk):
                raise ConnectUnavailable
            found.update(matches)
        return found

    def payment_data(
        self,
        interviewer_ids: list[int],
        connect_project_id: int,
        purpose: str,
        finance_user_id: int,
        finance_user_name: str,
    ) -> list[PaymentData]:
        """`POST /interviewers/payment-data`: a chave Pix completa de quem tem item a pagar no
        projeto. Cada acesso fica na trilha do titular no Connect. Só em memória: nunca gravar.
        Travada antes da virada (`writes_enabled=False`)."""
        self._writes()
        people: list[PaymentData] = []
        for start in range(0, len(interviewer_ids), PAYMENT_DATA_BATCH):
            body = _body(
                PaymentDataBody,
                interviewerIds=interviewer_ids[start : start + PAYMENT_DATA_BATCH],
                purpose=purpose,
                projectId=connect_project_id,
                onBehalfOf={"financeUserId": finance_user_id, "financeUserName": finance_user_name},
            )
            # Não repete sozinha: cada acesso à chave completa entra na trilha da pessoa no
            # Connect e gasta o teto diário, mesmo sem gravar nada.
            answer = _read(PaymentDataAnswer, self._post("/interviewers/payment-data", body))
            people.extend(
                PaymentData(
                    interviewer_id=item.interviewerId,
                    name=item.name,
                    pix_type=item.pixType,
                    pix_key=item.pixKey,
                    pix_key_updated_at=item.pixKeyUpdatedAt,
                )
                for item in answer.items
            )
        return people

    def payment_sheet_keys(
        self,
        connect_project_id: int,
        interviewer_ids: list[int],
        finance_user_id: int,
        finance_user_name: str,
    ) -> list[SheetPerson]:
        """`POST /projects/{id}/payment-sheet/with-pix` (contrato 4.11), em partes de até 200
        pessoas: a folha volta inteira, mas só as pedidas recebem a chave, e só elas voltam daqui.
        Cada chave entra na trilha do titular no Connect e gasta o teto diário: não repete sozinha
        e fica travada antes da virada. Só em memória: nunca gravar."""
        self._writes()
        people: list[SheetPerson] = []
        for start in range(0, len(interviewer_ids), PAYMENT_DATA_BATCH):
            batch = interviewer_ids[start : start + PAYMENT_DATA_BATCH]
            body = _body(
                PaymentSheetBody,
                purpose="payment_sheet",
                onBehalfOf={
                    "financeUserId": finance_user_id,
                    "financeUserName": finance_user_name[:120],
                },
                interviewerIds=batch,
            )
            path = f"/projects/{connect_project_id}/payment-sheet/with-pix"
            answer = _read(PaymentSheetPixAnswer, self._post(path, body))
            wanted = set(batch)
            people.extend(
                SheetPerson(
                    interviewer_id=item.interviewerId,
                    name=item.name,
                    to_pay=item.toPay,
                    payable=item.payable,
                    pix_type=item.pixType,
                    pix_key=item.pixKey,
                    pix_key_updated_at=item.pixKeyUpdatedAt,
                )
                for item in answer.items
                if item.interviewerId in wanted
            )
        return people

    # ---- Escrita: nunca repete sozinha ----

    def create_payment(self, order: PaymentOrder) -> PaymentApplied:
        """`POST /payments`, com `Idempotency-Key` = `payment_ref`: repetir o mesmo pedido devolve a
        mesma resposta por 24 h. Tudo ou nada. `ConnectRefused` se o Connect recusou
        (`already_paid`, `duplicate_e2e`, `amount_mismatch`...), `ConnectTimeout` se a resposta não
        voltou (o pedido pode ter sido aplicado: confira com `get_payment`)."""
        self._writes()
        body = _body(
            PaymentBody,
            paymentRef=order.payment_ref,
            e2eId=order.e2e_id,
            interviewerId=order.interviewer_id,
            projectId=order.connect_project_id,
            amount=_money(order.amount),
            paidOn=order.paid_on,
            interviewIds=order.interview_ids,
            advanceIds=order.advance_ids,
            confirmedBy={"financeUserId": order.confirmed_by_user_id},
        )
        answer = self._post("/payments", body, idempotency_key=order.payment_ref)
        return _applied(_read(PaymentAnswer, answer, write=True))

    def get_payment(self, payment_ref: str) -> PaymentApplied | None:
        """`GET /payments/{ref}`: None se o Connect não conhece a baixa."""
        try:
            answer = self._get(f"/payments/{quote(payment_ref, safe='')}", {}, not_found=True)
        except ConnectRefused as exc:
            if exc.code == "not_found":
                return None
            raise
        return _applied(_read(PaymentAnswer, answer))

    def reverse_payment(
        self,
        payment_ref: str,
        *,
        idempotency_key: str,
        reason: str,
        reversed_on: date,
        note: str,
        confirmed_by_user_id: int,
        approved_by_user_id: int | None = None,
    ) -> PaymentReversed:
        """`POST /payments/{ref}/reversal`: os itens voltam a "a pagar" (Q4, decidida em 05/11). A
        tela é o Desfazer baixa da conta Do Connect (fase 4, services/reversals.py)."""
        self._writes()
        body = _body(
            ReversalBody,
            reason=reason,
            reversedOn=reversed_on,
            note=note,
            confirmedBy={
                "financeUserId": confirmed_by_user_id,
                "approvedByFinanceUserId": approved_by_user_id,
            },
        )
        answer = self._post(
            f"/payments/{quote(payment_ref, safe='')}/reversal",
            body,
            idempotency_key=idempotency_key,
        )
        done = _read(ReversalAnswer, answer, write=True)
        return PaymentReversed(
            done.paymentRef, list(done.interviewIds), done.reversedAt, list(done.advanceIds)
        )
