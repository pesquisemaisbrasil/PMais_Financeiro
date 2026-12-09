"""O que o Financeiro pede ao P+ Connect, pela API de integração (spec integracao-com-o-connect).

A interface do que o Financeiro pede ao Connect. O contrato é o `contrato-api.md` do Connect e os
exemplos de `contract/v1/` (cópia em `tests/contract/v1/`); em produção essas rotas só existem na
rede interna do Docker, e sem conta de serviço configurada a resposta é "fora do ar". Antes da
virada, a escrita (baixa, cancelamento, chave completa) fica travada (`CONNECT_WRITES_ENABLED`).
Nos testes o Connect é sempre simulado (`tests/fakes.py`), e para ver a tela funcionando sem o
Connect há o `SimulatedConnect`, ligado só com `CONNECT_MODE=simulated` fora de produção. Nunca
acessa o banco do Connect.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Protocol

from core.config import (
    CONNECT_BASE_URL,
    CONNECT_CLIENT_ID,
    CONNECT_CLIENT_SECRET,
    CONNECT_MODE,
    CONNECT_WRITES_ENABLED,
    ENVIRONMENT,
)
from schemas.connect_contract import (
    BalanceRow,
    EventsPage,
    FiscalStatusAnswer,
    ProjectTeam,
    TeamMember,
)


class ConnectUnavailable(Exception):
    """O Connect não respondeu. Quem chama não grava nada e devolve 503."""


class ConnectTimeout(ConnectUnavailable):
    """O pedido saiu e a resposta não voltou: o Connect pode ter aplicado ou não."""


class ConnectBadAnswer(ConnectTimeout):
    """Deu 200, mas a resposta não é a do contrato (HTML de um proxy, campo faltando). Numa escrita
    a baixa pode ter sido aplicada, então vale como `ConnectTimeout`: confira com `get_payment`.
    `field` é só o nome do campo que faltou, nunca um valor da resposta."""

    def __init__(self, field: str | None = None) -> None:
        self.field = field
        super().__init__(field or "resposta fora do contrato")


class ConnectWritesOff(ConnectUnavailable):
    """A escrita no Connect ainda não foi ligada (`CONNECT_WRITES_ENABLED`): antes da virada, nada é
    baixado, desfeito ou pedido com a chave completa por aqui. O pedido nem sai do Financeiro."""


class ConnectRateLimited(ConnectUnavailable):
    """O Connect respondeu 429 a um pedido que não se repete sozinho: na chave completa, o teto
    diário de chaves ou o limite de 30 por minuto (`payment-data` e a folha com chave somados)."""


class ConnectRefused(Exception):
    """O Connect entendeu e recusou (`already_paid`, `duplicate_e2e`, `amount_mismatch`...).
    Nunca é corrigido sozinho: vira divergência para decisão humana. `request_id` é o
    `X-Request-Id` da chamada, para achar o pedido no log do Connect."""

    def __init__(self, code: str, request_id: str | None = None) -> None:
        self.code = code
        self.request_id = request_id
        super().__init__(code)


@dataclass(frozen=True)
class KeyMatch:
    # nulo = ninguém tem essa chave
    interviewer_id: int | None
    in_project: bool


@dataclass(frozen=True)
class ConnectProject:
    id: int
    title: str
    payment_term_days: int | None
    # quando o projeto mudou no Connect: a busca periódica continua daí
    updated_at: datetime | None = None
    # o resto do que o Connect manda (contrato 4.1 e 4.1.1): só leitura no Financeiro
    code: str | None = None
    roc: str | None = None
    status: str | None = None
    client_code: str | None = None
    client_name: str | None = None
    start_date: date | None = None
    finish_date: date | None = None
    value_per_interview: Decimal | None = None
    budget: Decimal | None = None


@dataclass(frozen=True)
class ConnectPayable:
    interview_id: int
    interviewer_id: int
    project_id: int
    amount: Decimal
    launched_at: datetime
    due_on: date
    # to_pay | covered (o adiantamento já pagou inteira) | paid | removed; desconhecido = não pagar
    status: str
    paid_on: date | None
    updated_at: datetime
    # a parte do `amount` que o adiantamento já pagou (relatório do adiantamento, seção 4.1)
    advance_covered: Decimal = Decimal("0.00")

    @property
    def net_amount(self) -> Decimal:
        """A parte do Financeiro: o que falta pagar (a pagar) ou o que saiu por baixa (paga), sem o
        que o adiantamento já pagou. É o valor que a baixa soma, nunca o `amount` cheio."""
        return self.amount - self.advance_covered


@dataclass(frozen=True)
class ConnectAdvance:
    """Adiantamento do Connect (`GET /projects/{id}/advances`): a pagar ou já pago, sem nome. O
    Financeiro o paga na mesma baixa das entrevistas (fase 1, Q63)."""

    advance_id: int
    interviewer_id: int
    project_id: int
    amount: Decimal
    launched_at: datetime
    due_on: date
    # to_pay | paid; desconhecido = não pagar
    status: str
    paid_on: date | None
    updated_at: datetime


@dataclass(frozen=True)
class PaymentOrder:
    payment_ref: str
    e2e_id: str
    interviewer_id: int
    connect_project_id: int
    amount: Decimal
    paid_on: date
    interview_ids: list[int]
    confirmed_by_user_id: int
    # adiantamentos da mesma pessoa e do mesmo projeto pagos pelo mesmo Pix (contrato 4.6)
    advance_ids: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class PaymentApplied:
    payment_ref: str
    interview_ids: list[int]
    applied_at: datetime
    advance_ids: list[int] = field(default_factory=list)
    # applied | reversed: o `GET /payments/{ref}` também diz se a baixa foi desfeita (fase 4)
    status: str = "applied"
    reversed_at: datetime | None = None


@dataclass(frozen=True)
class PaymentReversed:
    """A baixa desfeita no Connect (`POST /payments/{ref}/reversal`; Q4 decidida em 05/11, tela na
    fase 4 da integração): os itens voltam a "a pagar" lá."""

    payment_ref: str
    interview_ids: list[int]
    reversed_at: datetime
    advance_ids: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class PaymentData:
    """A chave Pix completa de uma pessoa (`POST /interviewers/payment-data`). Só em memória, para
    montar a planilha de pagamento: nunca gravada, e fora do `repr` para não ir parar em log."""

    interviewer_id: int
    name: str = field(repr=False)
    pix_type: str | None
    pix_key: str | None = field(repr=False)
    pix_key_updated_at: datetime | None


@dataclass(frozen=True)
class SheetPerson:
    """Uma pessoa da folha do projeto no Connect, com a chave completa
    (`POST /projects/{id}/payment-sheet/with-pix`): o que falta pagar a ela no projeto inteiro e a
    chave. Só em memória, para montar a planilha de pagamento: nunca gravada, e o nome e a chave
    fora do `repr` para não irem parar em log."""

    interviewer_id: int
    name: str = field(repr=False)
    to_pay: Decimal
    # False: saldo negativo, nada a pagar (o Connect manda a linha para o aviso)
    payable: bool
    pix_type: str | None
    pix_key: str | None = field(repr=False)
    pix_key_updated_at: datetime | None


class ConnectGateway(Protocol):
    # False antes da virada: baixa e chave completa não saem do Financeiro
    writes_enabled: bool

    def list_projects(self, updated_since: datetime | None = None) -> list[ConnectProject]:
        """`GET /projects`, todos ou só os que mudaram desde `updated_since`."""
        ...

    def list_payables(
        self, connect_project_id: int, interviewer_ids: list[int]
    ) -> list[ConnectPayable]:
        """`GET /payables`: itens a pagar (e pagos) das pessoas, seguindo o cursor até o fim."""
        ...

    def list_project_payables(
        self,
        connect_project_id: int,
        status: str | None = "to_pay",
        updated_since: datetime | None = None,
    ) -> list[ConnectPayable]:
        """`GET /payables` do projeto inteiro, de todas as pessoas. `status=None` traz todas as
        situações (a folha precisa das pagas e das devolvidas para não perder valor)."""
        ...

    def interviewer_names(self, interviewer_ids: list[int]) -> dict[int, str]:
        """`GET /interviewers`: nome de exibição, nunca a chave."""
        ...

    def fiscal_status(self, connect_project_id: int) -> FiscalStatusAnswer:
        """`GET /projects/{id}/fiscal-status`: modelo fiscal e situação da nota, sem nome."""
        ...

    def project_team(self, connect_project_id: int) -> ProjectTeam | None:
        """`GET /projects/{id}`: a coordenação e a supervisão do projeto, para a Conferência do
        Connect dizer com quem falar. Os nomes ficam só em memória, nunca gravados. None: o
        projeto não tem equipe no Connect (ou o Connect não o conhece mais)."""
        ...

    def list_advances(self, connect_project_id: int) -> list[ConnectAdvance]:
        """`GET /projects/{id}/advances`: os adiantamentos do projeto, a pagar e pagos."""
        ...

    def balances(self, connect_project_id: int) -> list[BalanceRow]:
        """`GET /projects/{id}/balances`: o saldo de cada pessoa (feito, pago, adiantado, a pagar).
        Só ids e valores."""
        ...

    def match_pix_keys(self, connect_project_id: int, keys: dict[str, str]) -> dict[str, KeyMatch]:
        """`POST /pix-key-matches`: recebe {ref: chave normalizada} (até 500 por chamada) e
        devolve {ref: quem é}. Só o Connect conhece as chaves."""
        ...

    def create_payment(self, order: PaymentOrder) -> PaymentApplied:
        """`POST /payments`, com `Idempotency-Key` = `payment_ref`. Tudo ou nada. Levanta
        `ConnectRefused` se o Connect recusou e `ConnectTimeout` se a resposta não voltou."""
        ...

    def get_payment(self, payment_ref: str) -> PaymentApplied | None:
        """`GET /payments/{ref}`: None se o Connect não conhece o pedido."""
        ...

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
        """`POST /payments/{ref}/reversal` (fase 4), com o `Idempotency-Key` do pedido de desfazer.
        `ConnectRefused` (`not_reversible`, `not_found`...) e `ConnectTimeout` como na baixa."""
        ...

    def payment_sheet_keys(
        self,
        connect_project_id: int,
        interviewer_ids: list[int],
        finance_user_id: int,
        finance_user_name: str,
    ) -> list[SheetPerson]:
        """A folha com a chave completa, só das pessoas pedidas (`purpose=payment_sheet`). Travada
        antes da virada (`ConnectWritesOff`); `ConnectRateLimited` no teto de chaves."""
        ...

    def events_page(self, after: int = 0, limit: int = 500) -> EventsPage:
        """`GET /events?after=`: os avisos do webhook em ordem de `seq` (fase 2). Só ids."""
        ...


class UnavailableConnect:
    """Enquanto a API do Connect não existe no ambiente."""

    writes_enabled = True

    def list_projects(self, updated_since: datetime | None = None) -> list[ConnectProject]:
        raise ConnectUnavailable

    def list_payables(
        self, connect_project_id: int, interviewer_ids: list[int]
    ) -> list[ConnectPayable]:
        raise ConnectUnavailable

    def list_project_payables(
        self,
        connect_project_id: int,
        status: str | None = "to_pay",
        updated_since: datetime | None = None,
    ) -> list[ConnectPayable]:
        raise ConnectUnavailable

    def interviewer_names(self, interviewer_ids: list[int]) -> dict[int, str]:
        raise ConnectUnavailable

    def fiscal_status(self, connect_project_id: int) -> FiscalStatusAnswer:
        raise ConnectUnavailable

    def project_team(self, connect_project_id: int) -> ProjectTeam | None:
        raise ConnectUnavailable

    def list_advances(self, connect_project_id: int) -> list[ConnectAdvance]:
        raise ConnectUnavailable

    def balances(self, connect_project_id: int) -> list[BalanceRow]:
        raise ConnectUnavailable

    def match_pix_keys(self, connect_project_id: int, keys: dict[str, str]) -> dict[str, KeyMatch]:
        raise ConnectUnavailable

    def create_payment(self, order: PaymentOrder) -> PaymentApplied:
        raise ConnectUnavailable

    def get_payment(self, payment_ref: str) -> PaymentApplied | None:
        raise ConnectUnavailable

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
        raise ConnectUnavailable

    def payment_sheet_keys(
        self,
        connect_project_id: int,
        interviewer_ids: list[int],
        finance_user_id: int,
        finance_user_name: str,
    ) -> list[SheetPerson]:
        raise ConnectUnavailable

    def events_page(self, after: int = 0, limit: int = 500) -> EventsPage:
        raise ConnectUnavailable


SIMULATED_IN_PROJECT = "maria.exemplo@exemplo.com"
SIMULATED_OUT_OF_PROJECT = "joao.exemplo@exemplo.com"


class SimulatedConnect:
    """Connect de mentira, só para dev e E2E (dados fictícios). Conhece duas chaves: a de uma
    pessoa do projeto (id 87) e a de uma que recebeu sem estar nele (id 91). Aplica toda baixa.
    Não lê projeto nem item: esses vêm do que o seed gravou no espelho."""

    writes_enabled = True

    def list_projects(self, updated_since: datetime | None = None) -> list[ConnectProject]:
        return []

    def list_payables(
        self, connect_project_id: int, interviewer_ids: list[int]
    ) -> list[ConnectPayable]:
        return []

    def list_project_payables(
        self,
        connect_project_id: int,
        status: str | None = "to_pay",
        updated_since: datetime | None = None,
    ) -> list[ConnectPayable]:
        return []

    def fiscal_status(self, connect_project_id: int) -> FiscalStatusAnswer:
        return FiscalStatusAnswer(items=[])

    def project_team(self, connect_project_id: int) -> ProjectTeam | None:
        # equipe fictícia, para a Conferência do Connect mostrar com quem falar
        return ProjectTeam(
            coordinator=TeamMember(name="Coordenadora Exemplo"),
            supervisors=[
                TeamMember(name="Supervisora Exemplo", responsible=True),
                TeamMember(name="Supervisor Exemplo", responsible=False),
            ],
        )

    def list_advances(self, connect_project_id: int) -> list[ConnectAdvance]:
        return []

    def balances(self, connect_project_id: int) -> list[BalanceRow]:
        # saldo fictício da pessoa do projeto, para a tela de comprovantes mostrar o painel
        return [
            BalanceRow(
                interviewerId=87,
                earned=Decimal("120.00"),
                paid=Decimal("80.00"),
                netPayable=Decimal("40.00"),
                totalToPay=Decimal("40.00"),
            )
        ]

    def interviewer_names(self, interviewer_ids: list[int]) -> dict[int, str]:
        names = {87: "Maria Exemplo", 91: "João Exemplo"}
        return {i: names[i] for i in interviewer_ids if i in names}

    def match_pix_keys(self, connect_project_id: int, keys: dict[str, str]) -> dict[str, KeyMatch]:
        known = {
            SIMULATED_IN_PROJECT: KeyMatch(87, True),
            SIMULATED_OUT_OF_PROJECT: KeyMatch(91, False),
        }
        return {ref: known.get(key, KeyMatch(None, False)) for ref, key in keys.items()}

    def create_payment(self, order: PaymentOrder) -> PaymentApplied:
        return PaymentApplied(
            order.payment_ref, order.interview_ids, datetime.now(UTC), order.advance_ids
        )

    def get_payment(self, payment_ref: str) -> PaymentApplied | None:
        return None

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
        # desfaz toda baixa: os itens a pagar de novo vêm do que o Financeiro guardou
        return PaymentReversed(payment_ref, [], datetime.now(UTC))

    def payment_sheet_keys(
        self,
        connect_project_id: int,
        interviewer_ids: list[int],
        finance_user_id: int,
        finance_user_name: str,
    ) -> list[SheetPerson]:
        # a pessoa do projeto tem a chave fictícia; as outras, sem chave. Nada a menos no Connect
        plenty = Decimal("9999.00")
        return [
            SheetPerson(i, "Maria Exemplo", plenty, True, "email", SIMULATED_IN_PROJECT, None)
            if i == 87
            else SheetPerson(i, "Pessoa Exemplo", plenty, True, None, None, None)
            for i in interviewer_ids
        ]

    def events_page(self, after: int = 0, limit: int = 500) -> EventsPage:
        return EventsPage(items=[])


def get_connect() -> ConnectGateway:
    """Dependência das rotas. Os testes trocam por um Connect simulado."""
    if CONNECT_MODE == "simulated" and ENVIRONMENT != "production":
        return SimulatedConnect()
    if CONNECT_BASE_URL and CONNECT_CLIENT_ID and CONNECT_CLIENT_SECRET:
        return _http_connect()
    return UnavailableConnect()


_http: ConnectGateway | None = None


def _http_connect() -> ConnectGateway:
    """Um cliente só para a API toda: ele guarda o token até perto de vencer."""
    global _http
    if _http is None:
        from services import integration_calls
        from services.connect_http import HttpConnect

        _http = HttpConnect(
            CONNECT_BASE_URL,
            CONNECT_CLIENT_ID,
            CONNECT_CLIENT_SECRET,
            production=ENVIRONMENT == "production",
            writes_enabled=CONNECT_WRITES_ENABLED,
            # cada chamada vira uma linha em integration_call_logs (fase 5), pela fila: a chamada
            # não espera o banco nem segura a trava do token
            on_call=integration_calls.enqueue,
        )
    return _http
