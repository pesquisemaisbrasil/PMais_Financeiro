"""O P+ Connect simulado: nos testes do Financeiro ele nunca é o de verdade."""

from dataclasses import replace
from datetime import UTC, date, datetime

from schemas.connect_contract import (
    BalanceRow,
    EventEnvelope,
    EventsPage,
    FiscalStatusAnswer,
    FiscalStatusRow,
    ProjectTeam,
)
from services.connect_gateway import (
    ConnectAdvance,
    ConnectPayable,
    ConnectProject,
    ConnectRateLimited,
    ConnectRefused,
    ConnectTimeout,
    ConnectUnavailable,
    ConnectWritesOff,
    KeyMatch,
    PaymentApplied,
    PaymentOrder,
    PaymentReversed,
    SheetPerson,
)


class FakeConnect:
    """Conhece uma lista de chaves já normalizadas. Guarda o que foi perguntado e pedido.

    - `down`: tudo levanta `ConnectUnavailable`.
    - `refuse`: `create_payment` recusa com esse código (ex.: `already_paid`).
    - `payment_down`: só `create_payment` e `get_payment` ficam fora do ar.
    - `lose_response`: o próximo `create_payment` aplica mas a resposta não volta (timeout).
    - `lose_request`: o próximo `create_payment` nem chega ao Connect (timeout).
    - `writes_enabled`: False simula a escrita travada antes da virada.
    - `sheet`: a folha do Connect com a chave completa, por pessoa; `sheet_limited` responde 429.
    - Desfazer baixa (fase 4): `reverse_refuse` recusa com esse código; `reverse_lose_response` e
      `reverse_lose_request` como na baixa; `reverse_down` deixa só o desfazer fora do ar;
      `reverse_timeouts` é quantos pedidos seguidos não chegam (timeout); `reverse_in_progress`
      responde 409 `idempotency_conflict`, como o Connect com o mesmo pedido ainda em andamento.
    - Como o Connect (`_e2e_in_use`), o mesmo Pix não paga duas vezes enquanto a baixa dele vale:
      `duplicate_e2e`. Depois de desfeita, o ID fica livre.
    """

    writes_enabled = True

    def __init__(
        self,
        known: dict[str, KeyMatch] | None = None,
        down: bool = False,
        projects: list[ConnectProject] | None = None,
        payables: list[ConnectPayable] | None = None,
        names: dict[int, str] | None = None,
        fiscal: dict[int, tuple[str | None, str | None]] | None = None,
        advances: list[ConnectAdvance] | None = None,
        balance_rows: list[BalanceRow] | None = None,
    ) -> None:
        self.known = known or {}
        self.down = down
        self.projects = projects or []
        self.payables = payables or []
        self.names = names or {}
        # {pessoa: (modelo fiscal, situação da nota)} de todos os projetos
        self.fiscal = fiscal or {}
        self.advances = advances or []
        self.balance_rows = balance_rows or []
        # a equipe de `GET /projects/{id}` (Conferência do Connect), e de quais projetos foi pedida
        self.team: ProjectTeam | None = None
        self.teams_read: list[int] = []
        self.refuse: str | None = None
        self.lose_response = False
        self.lose_request = False
        self.payment_down = False
        self.calls: list[tuple[int, dict[str, str]]] = []
        self.orders: list[PaymentOrder] = []
        self.applied: dict[str, PaymentApplied] = {}
        # o `updated_since` de cada leitura de projetos (a busca periódica)
        self.projects_since: list[datetime | None] = []
        # o (projeto, `updated_since`) de cada leitura da folha do projeto inteiro
        self.payables_since: list[tuple[int, datetime | None]] = []
        # o feed `GET /events` (fase 2): os avisos guardados, o menor `seq` que sobrou do expurgo
        # e o `after` de cada leitura
        self.events: list[EventEnvelope] = []
        self.oldest_seq: int | None = None
        self.events_after: list[int] = []
        # quantos projetos cada leitura de adiantamentos pediu (a folha periódica e o evento)
        self.advances_read: list[int] = []
        # a folha com a chave (fase 3): {pessoa: linha} e cada pedido (projeto, pessoas, quem)
        self.sheet: dict[int, SheetPerson] = {}
        self.sheet_limited = False
        self.sheet_refused: str | None = None
        self.sheet_calls: list[tuple[int, list[int], int, str]] = []
        # desfazer baixa (fase 4): cada pedido (ref, chave, motivo, dia, nota, quem) e a resposta
        # guardada por chave, como o Connect faz com o Idempotency-Key
        self.reversals: list[tuple[str, str, str, date, str, int]] = []
        self.reversed_by_key: dict[str, PaymentReversed] = {}
        self.reverse_refuse: str | None = None
        self.reverse_lose_response = False
        self.reverse_lose_request = False
        self.reverse_down = False
        self.reverse_timeouts = 0
        self.reverse_in_progress = False
        # o Pix (e2eId) de cada baixa, para o `duplicate_e2e`
        self.e2e_of: dict[str, str] = {}

    def _check(self) -> None:
        if self.down:
            raise ConnectUnavailable

    def list_projects(self, updated_since: datetime | None = None) -> list[ConnectProject]:
        self._check()
        self.projects_since.append(updated_since)
        return [
            p
            for p in self.projects
            if updated_since is None or p.updated_at is None or p.updated_at >= updated_since
        ]

    def list_payables(
        self, connect_project_id: int, interviewer_ids: list[int]
    ) -> list[ConnectPayable]:
        self._check()
        return [
            p
            for p in self.payables
            if p.project_id == connect_project_id and p.interviewer_id in interviewer_ids
        ]

    def list_project_payables(
        self,
        connect_project_id: int,
        status: str | None = "to_pay",
        updated_since: datetime | None = None,
    ) -> list[ConnectPayable]:
        self._check()
        self.payables_since.append((connect_project_id, updated_since))
        return [
            p
            for p in self.payables
            if p.project_id == connect_project_id
            and (status is None or p.status == status)
            and (updated_since is None or p.updated_at >= updated_since)
        ]

    def fiscal_status(self, connect_project_id: int) -> FiscalStatusAnswer:
        self._check()
        people = {p.interviewer_id for p in self.payables if p.project_id == connect_project_id}
        return FiscalStatusAnswer(
            items=[
                FiscalStatusRow(interviewerId=i, fiscalModel=model, invoiceStatus=status)
                for i, (model, status) in self.fiscal.items()
                if i in people
            ]
        )

    def project_team(self, connect_project_id: int) -> ProjectTeam | None:
        self._check()
        self.teams_read.append(connect_project_id)
        return self.team

    def list_advances(self, connect_project_id: int) -> list[ConnectAdvance]:
        self._check()
        self.advances_read.append(connect_project_id)
        return [a for a in self.advances if a.project_id == connect_project_id]

    def balances(self, connect_project_id: int) -> list[BalanceRow]:
        self._check()
        return list(self.balance_rows)

    def interviewer_names(self, interviewer_ids: list[int]) -> dict[int, str]:
        self._check()
        return {i: self.names[i] for i in interviewer_ids if i in self.names}

    def match_pix_keys(self, connect_project_id: int, keys: dict[str, str]) -> dict[str, KeyMatch]:
        self.calls.append((connect_project_id, dict(keys)))
        self._check()
        return {
            ref: self.known.get(key, KeyMatch(interviewer_id=None, in_project=False))
            for ref, key in keys.items()
        }

    def create_payment(self, order: PaymentOrder) -> PaymentApplied:
        self._check()
        if not self.writes_enabled:
            raise ConnectWritesOff
        if self.payment_down:
            raise ConnectUnavailable
        self.orders.append(order)
        if self.lose_request:
            self.lose_request = False
            raise ConnectTimeout
        if self.refuse:
            raise ConnectRefused(self.refuse)
        if order.payment_ref not in self.applied and any(
            e2e == order.e2e_id and self.applied[ref].status == "applied"
            for ref, e2e in self.e2e_of.items()
        ):
            raise ConnectRefused("duplicate_e2e")
        self.e2e_of.setdefault(order.payment_ref, order.e2e_id)
        # o mesmo Idempotency-Key devolve o que já foi aplicado, sem aplicar de novo
        done = self.applied.setdefault(
            order.payment_ref,
            PaymentApplied(
                order.payment_ref, order.interview_ids, datetime.now(UTC), order.advance_ids
            ),
        )
        if self.lose_response:
            self.lose_response = False
            raise ConnectTimeout
        return done

    def get_payment(self, payment_ref: str) -> PaymentApplied | None:
        self._check()
        if self.payment_down:
            raise ConnectUnavailable
        return self.applied.get(payment_ref)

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
        self._check()
        if not self.writes_enabled:
            raise ConnectWritesOff
        if self.payment_down or self.reverse_down:
            raise ConnectUnavailable
        self.reversals.append(
            (payment_ref, idempotency_key, reason, reversed_on, note, confirmed_by_user_id)
        )
        if self.reverse_lose_request:
            self.reverse_lose_request = False
            raise ConnectTimeout
        if self.reverse_timeouts > 0:
            self.reverse_timeouts -= 1
            raise ConnectTimeout
        if self.reverse_in_progress:
            raise ConnectRefused("idempotency_conflict")
        if self.reverse_refuse:
            raise ConnectRefused(self.reverse_refuse)
        # a mesma chave devolve a mesma resposta, sem desfazer de novo
        if idempotency_key in self.reversed_by_key:
            return self.reversed_by_key[idempotency_key]
        paid = self.applied.get(payment_ref)
        if paid is None:
            raise ConnectRefused("not_found")
        if paid.status == "reversed":
            raise ConnectRefused("not_reversible")
        now = datetime.now(UTC)
        self.applied[payment_ref] = replace(paid, status="reversed", reversed_at=now)
        done = PaymentReversed(payment_ref, list(paid.interview_ids), now, list(paid.advance_ids))
        self.reversed_by_key[idempotency_key] = done
        if self.reverse_lose_response:
            self.reverse_lose_response = False
            raise ConnectTimeout
        return done

    def payment_sheet_keys(
        self,
        connect_project_id: int,
        interviewer_ids: list[int],
        finance_user_id: int,
        finance_user_name: str,
    ) -> list[SheetPerson]:
        self._check()
        if not self.writes_enabled:
            raise ConnectWritesOff
        self.sheet_calls.append(
            (connect_project_id, list(interviewer_ids), finance_user_id, finance_user_name)
        )
        if self.sheet_limited:
            raise ConnectRateLimited
        if self.sheet_refused:
            raise ConnectRefused(self.sheet_refused)
        return [self.sheet[i] for i in interviewer_ids if i in self.sheet]

    def events_page(self, after: int = 0, limit: int = 500) -> EventsPage:
        self._check()
        self.events_after.append(after)
        items = sorted((e for e in self.events if e.seq > after), key=lambda e: e.seq)[:limit]
        oldest = self.oldest_seq or min((e.seq for e in self.events), default=None)
        return EventsPage(
            items=items,
            nextCursor=str(items[-1].seq) if items else None,
            oldestAvailableSeq=oldest,
        )
