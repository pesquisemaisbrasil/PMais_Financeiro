"""O contrato com o P+ Connect: os exemplos que o Connect publica em `contract/v1/` (cópia em
`tests/contract/v1/`, origem em `tests/contract/ORIGEM.md`) são lidos pelos modelos do Financeiro.

Falha quando:
- um arquivo do contrato não tem modelo (rota, erro ou evento novo do Connect);
- um exemplo traz campo que os modelos não leem (campo novo: decidir de propósito se lê ou ignora);
- um código de erro ou um tipo de evento aparece ou some sem decisão;
- o pedido que o Financeiro monta sai com campos diferentes dos do exemplo.

Mudou o contrato no Connect: rode `scripts/atualizar-contrato-connect.sh` e ajuste os modelos.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from schemas import connect_contract as c
from services.connect_gateway import PaymentOrder
from services.connect_http import HttpConnect
from tests.test_connect_http import BASE, SECRET, FakeResponse, FakeSession, token

CONTRACT = Path(__file__).parent / "contract" / "v1"

MODELS: dict[str, type[BaseModel]] = {
    "oauth-token.post.response.200.json": c.TokenAnswer,
    "projects.get.response.200.json": c.ProjectsPage,
    "projects.get.response.200.detail.json": c.ProjectDetail,
    "projects-payment-sheet.get.response.200.json": c.PaymentSheetAnswer,
    "projects-payment-sheet-with-pix.post.request.json": c.PaymentSheetBody,
    "projects-payment-sheet-with-pix.post.request.one-person.json": c.PaymentSheetBody,
    "projects-payment-sheet-with-pix.post.response.200.json": c.PaymentSheetPixAnswer,
    "projects-budget.get.response.200.json": c.BudgetAnswer,
    "projects-balances.get.response.200.json": c.BalancesAnswer,
    "projects-advances.get.response.200.json": c.AdvancesAnswer,
    "projects-fiscal-status.get.response.200.json": c.FiscalStatusAnswer,
    "payables.get.response.200.json": c.PayablesPage,
    "interviewers.get.response.200.json": c.InterviewersPage,
    "interviewers-payment-data.post.request.json": c.PaymentDataBody,
    "interviewers-payment-data.post.response.200.json": c.PaymentDataAnswer,
    "pix-key-matches.post.request.json": c.KeyMatchesBody,
    "pix-key-matches.post.response.200.json": c.KeyMatchesAnswer,
    "payments.post.request.json": c.PaymentBody,
    "payments.post.request.with-advance.json": c.PaymentBody,
    "payments.post.response.201.json": c.PaymentAnswer,
    "payments.get.response.200.json": c.PaymentAnswer,
    "payments-reversal.post.request.json": c.ReversalBody,
    "payments-reversal.post.response.200.json": c.ReversalAnswer,
    "payables-returns.post.request.json": c.ReturnBody,
    "payables-returns.post.response.201.json": c.ReturnAnswer,
    "events.get.response.200.json": c.EventsPage,
}


def _files(folder: str = "") -> list[str]:
    root = CONTRACT / folder if folder else CONTRACT
    return sorted(p.relative_to(CONTRACT).as_posix() for p in root.rglob("*.json"))


def _load(name: str) -> Any:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


def _model_for(name: str) -> type[BaseModel] | None:
    if name.startswith("errors/"):
        return c.ErrorAnswer
    if name.startswith("events/"):
        return c.EventEnvelope
    return MODELS.get(name)


def _unknown(data: Any, read: Any, path: str = "") -> list[str]:
    """Os campos do exemplo que o modelo não leu (o `extra="ignore"` os descarta em silêncio)."""
    if isinstance(data, dict) and isinstance(read, dict):
        found = [f"{path}{key}" for key in data if key not in read]
        for key in data:
            if key in read:
                found += _unknown(data[key], read[key], f"{path}{key}.")
        return found
    if isinstance(data, list) and isinstance(read, list):
        found = []
        for index, (left, right) in enumerate(zip(data, read, strict=False)):
            found += _unknown(left, right, f"{path}{index}.")
        return found
    return []


def test_the_copy_of_the_contract_is_in_the_repository() -> None:
    assert (CONTRACT.parent / "ORIGEM.md").exists()
    assert _files("errors") and _files("events") and MODELS


def test_every_file_of_the_contract_has_a_model() -> None:
    assert [name for name in _files() if _model_for(name) is None] == []


def test_every_mapped_example_still_exists() -> None:
    assert sorted(set(MODELS) - set(_files())) == []


@pytest.mark.parametrize("name", _files())
def test_each_example_is_read_without_leaving_a_field_behind(name: str) -> None:
    data = _load(name)
    model = _model_for(name)
    assert model is not None
    read = model.model_validate(data).model_dump(mode="json")
    assert _unknown(data, read) == []


@pytest.mark.parametrize("name", _files("events"))
def test_each_event_has_a_known_type_and_its_data_is_read(name: str) -> None:
    envelope = c.EventEnvelope.model_validate(_load(name))
    assert envelope.version == 1
    model = c.EVENT_DATA.get(envelope.type)
    assert model is not None, f"evento novo do Connect: {envelope.type}"
    read = model.model_validate(envelope.data).model_dump(mode="json")
    assert _unknown(envelope.data, read) == []


def test_every_known_event_type_has_an_example() -> None:
    types = {c.EventEnvelope.model_validate(_load(name)).type for name in _files("events")}
    assert types == set(c.EVENT_DATA)


@pytest.mark.parametrize("name", _files("errors"))
def test_each_error_code_is_known_and_named_after_its_file(name: str) -> None:
    error = c.ErrorAnswer.model_validate(_load(name))
    assert error.code == Path(name).stem
    assert error.code in c.ERROR_CODES
    assert error.detail  # vai para a tela: nunca vazio


def test_every_known_error_code_has_an_example() -> None:
    assert {Path(name).stem for name in _files("errors")} == set(c.ERROR_CODES)


# ---- O que o Financeiro manda tem os campos do exemplo ----


@pytest.fixture
def session() -> FakeSession:
    fake = FakeSession()
    fake.add("POST /oauth/token", token())
    return fake


@pytest.fixture
def connect(session: FakeSession) -> HttpConnect:
    return HttpConnect(BASE, "financeiro-teste", SECRET, session=session, writes_enabled=True)


@pytest.mark.parametrize(
    "example", ["payments.post.request.json", "payments.post.request.with-advance.json"]
)
def test_the_payment_we_send_is_the_one_in_the_contract(
    connect: HttpConnect, session: FakeSession, example: str
) -> None:
    expected = _load(example)
    session.add(
        "POST /integrations/v1/payments",
        FakeResponse(201, _load("payments.post.response.201.json")),
    )
    connect.create_payment(
        PaymentOrder(
            payment_ref=expected["paymentRef"],
            e2e_id=expected["e2eId"],
            interviewer_id=expected["interviewerId"],
            connect_project_id=expected["projectId"],
            amount=Decimal(expected["amount"]),
            paid_on=date.fromisoformat(expected["paidOn"]),
            interview_ids=expected["interviewIds"],
            confirmed_by_user_id=expected["confirmedBy"]["financeUserId"],
            advance_ids=expected["advanceIds"],
        )
    )
    call = session.calls[-1]
    assert call["json"] == expected
    assert call["headers"]["Idempotency-Key"] == expected["paymentRef"]


def test_the_reversal_we_send_is_the_one_in_the_contract(
    connect: HttpConnect, session: FakeSession
) -> None:
    expected = _load("payments-reversal.post.request.json")
    session.add(
        "POST /integrations/v1/payments/fin-pay-000231/reversal",
        FakeResponse(200, _load("payments-reversal.post.response.200.json")),
    )
    connect.reverse_payment(
        "fin-pay-000231",
        idempotency_key="fin-rev-000012",
        reason=expected["reason"],
        reversed_on=date.fromisoformat(expected["reversedOn"]),
        note=expected["note"],
        confirmed_by_user_id=expected["confirmedBy"]["financeUserId"],
        approved_by_user_id=expected["confirmedBy"]["approvedByFinanceUserId"],
    )
    assert session.calls[-1]["json"] == expected


def test_the_key_match_and_the_payment_data_we_send_are_the_ones_in_the_contract(
    connect: HttpConnect, session: FakeSession
) -> None:
    keys = _load("pix-key-matches.post.request.json")
    session.add(
        "POST /integrations/v1/pix-key-matches",
        FakeResponse(200, _load("pix-key-matches.post.response.200.json")),
    )
    connect.match_pix_keys(keys["projectId"], {k["ref"]: k["pixKey"] for k in keys["keys"]})
    assert session.calls[-1]["json"] == keys

    data = _load("interviewers-payment-data.post.request.json")
    session.add(
        "POST /integrations/v1/interviewers/payment-data",
        FakeResponse(200, _load("interviewers-payment-data.post.response.200.json")),
    )
    connect.payment_data(
        data["interviewerIds"],
        data["projectId"],
        data["purpose"],
        data["onBehalfOf"]["financeUserId"],
        data["onBehalfOf"]["financeUserName"],
    )
    assert session.calls[-1]["json"] == data


def test_the_payment_sheet_with_keys_we_ask_is_the_one_in_the_contract(
    connect: HttpConnect, session: FakeSession
) -> None:
    """A folha com chave (4.11): o pedido sai como o exemplo, e só voltam as pessoas pedidas."""
    data = _load("projects-payment-sheet-with-pix.post.request.json")
    session.add(
        "POST /integrations/v1/projects/12/payment-sheet/with-pix",
        FakeResponse(200, _load("projects-payment-sheet-with-pix.post.response.200.json")),
    )
    people = connect.payment_sheet_keys(
        12,
        data["interviewerIds"],
        data["onBehalfOf"]["financeUserId"],
        data["onBehalfOf"]["financeUserName"],
    )
    assert session.calls[-1]["json"] == data
    maria = next(p for p in people if p.interviewer_id == 87)
    assert (maria.to_pay, maria.payable, maria.pix_type) == (Decimal("190.00"), True, "email")
    assert maria.pix_key == "maria.exemplo@exemplo.com"
    assert "maria.exemplo@exemplo.com" not in repr(people)
    assert "Maria Exemplo" not in repr(people)
    joao = next(p for p in people if p.interviewer_id == 91)
    assert (joao.payable, joao.pix_key) == (False, None)


def test_the_full_pix_key_never_shows_in_the_repr_of_what_was_read() -> None:
    answer = c.PaymentDataAnswer.model_validate(
        _load("interviewers-payment-data.post.response.200.json")
    )
    assert "maria.exemplo@exemplo.com" not in repr(answer)
    assert "Maria Exemplo" not in repr(answer)
