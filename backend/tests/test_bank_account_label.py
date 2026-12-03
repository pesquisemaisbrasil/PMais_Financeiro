# ruff: noqa: F811  (as fixtures importadas são reusadas pelo nome)
"""A conta bancária aparece com o código e o nome em todo lugar (02/12, pedido do Bruno).

Havia contas de nome quase igual ("Banco Itau" da IHEA e "Banco Itaú" da Pesquise Mais), e uma
baixa dada numa conta foi procurada na outra. O código do sistema antigo vai junto:
"1 · Banco Itaú".
"""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from models.reference import BankAccount
from services.payable import today
from tests.test_payables import auth, create, payment, world  # noqa: F401


def test_the_label_is_the_code_and_the_name() -> None:
    assert BankAccount(name="Banco Itaú", legacyCode="1").label == "1 · Banco Itaú"
    # sem código (conta nova, cadastrada aqui), só o nome
    assert BankAccount(name="Banco Itaú", legacyCode=None).label == "Banco Itaú"
    assert BankAccount(name="Banco Itaú", legacyCode="  ").label == "Banco Itaú"


def test_the_code_goes_with_the_account_everywhere(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], db_session: Session
) -> None:
    world["account"].legacyCode = "7"
    db_session.commit()

    # nas escolhas (a referência das telas)
    accounts = client.get("/reference", headers=auth).json()["bankAccounts"]
    mine = next(a for a in accounts if a["id"] == world["account"].id)
    assert mine["legacyCode"] == "7"

    # na baixa da conta e no histórico
    created = create(client, auth, world)
    paid = client.post(
        f"/payables/{created['id']}/payments", json=payment(world, amount="100.00"), headers=auth
    )
    assert paid.status_code == 200, paid.text
    detail = client.get(f"/payables/{created['id']}", headers=auth).json()
    assert detail["payments"][0]["bankAccountName"] == "7 · Itaú · PPlus"
    assert any("(7 · Itaú · PPlus)" in event["text"] for event in detail["events"])

    # no saldo do mês da Conferência bancária
    month = today().strftime("%Y-%m")
    balances = client.get(f"/bank-balances?month={month}", headers=auth).json()["accounts"]
    assert next(a for a in balances if a["id"] == world["account"].id)["name"] == "7 · Itaú · PPlus"
