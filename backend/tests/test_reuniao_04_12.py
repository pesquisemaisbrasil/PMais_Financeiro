"""Pedidos da reunião de 04/12/2026 com o financeiro (registro em
docs/transcricoes/2026-12-04-revisao-e-testes-do-financeiro.md): mostrar todas as contas numa
página só e, na conta com rateio, ver só a parte do projeto procurado."""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from models.reference import (
    BankAccount,
    BusinessUnit,
    Company,
    CostCenter,
    Customer,
    ExpenseCategory,
    PaymentMethod,
    Project,
    Supplier,
)
from models.user import User
from services.auth import create_access_token
from services.payable import searched_project_code, today


@pytest.fixture
def world(db_session: Session) -> dict[str, Any]:
    company = Company(name="PPlus")
    db_session.add(company)
    db_session.flush()
    records: dict[str, Any] = {
        "company": company,
        "unit": BusinessUnit(company_id=company.id, name="Consumo SP"),
        "account": BankAccount(company_id=company.id, name="Itaú · PPlus"),
        "cost_center": CostCenter(name="Campo"),
        "category": ExpenseCategory(code="2.04", name="Material e gráfica"),
        "revenue": ExpenseCategory(code="1.01", name="Receita de pesquisa", kind="receita"),
        "method": PaymentMethod(name="Pix"),
        "supplier": Supplier(nickname="Ponto Certo", name="Gráfica Ponto Certo"),
        "customer": Customer(nickname="Cliente", name="Cliente SA"),
        "p1771": Project(code="1771", title="Pesquisa A"),
        "p1647": Project(code="1647", title="Pesquisa B"),
        "p1734": Project(code="1734", title="Pesquisa C"),
        "p1700": Project(code="1700", title="Pesquisa D"),
    }
    db_session.add_all([value for key, value in records.items() if key != "company"])
    db_session.commit()
    return records


@pytest.fixture
def auth(make_user: Callable[..., User]) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(make_user().id)}"}


def create(
    client: TestClient,
    auth: dict[str, str],
    world: dict[str, Any],
    amount: str,
    parts: list[tuple[str, str]],
    description: str = "Folha de pagamento",
    adjustments: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    on = today().isoformat()
    response = client.post(
        "/payables",
        json={
            "issueDate": on,
            "dueDate": on,
            "amount": amount,
            "supplierId": world["supplier"].id,
            "categoryId": world["category"].id,
            "companyId": world["company"].id,
            "unitId": world["unit"].id,
            "costCenterId": world["cost_center"].id,
            "paymentMethodId": world["method"].id,
            "description": description,
            "allocations": [
                {"projectId": world[project].id, "amount": value} for project, value in parts
            ],
            "adjustments": adjustments or [],
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def listing(client: TestClient, auth: dict[str, str], **params: Any) -> dict[str, Any]:
    response = client.get("/payables", params={"mode": "tudo", **params}, headers=auth)
    assert response.status_code == 200, response.text
    return dict(response.json())


@pytest.fixture
def split(client: TestClient, auth: dict[str, str], world: dict[str, Any]) -> dict[str, Any]:
    """Uma nota de R$ 10.000 rateada em três projetos e uma conta separada do 1771."""
    shared = create(
        client,
        auth,
        world,
        "10000.00",
        [("p1771", "5000.00"), ("p1647", "3000.00"), ("p1734", "2000.00")],
    )
    alone = create(client, auth, world, "700.00", [("p1771", "700.00")], "Outra nota")
    return {"shared": shared, "alone": alone}


# ---- Mostrar todas ----


def test_the_list_shows_12_by_default_and_all_with_page_size_zero(
    client: TestClient, auth: dict[str, str], world: dict[str, Any]
) -> None:
    for value in range(1, 15):
        create(client, auth, world, f"{value}.00", [("p1771", f"{value}.00")])
    first = listing(client, auth)
    assert (len(first["items"]), first["pageSize"], first["total"]) == (12, 12, 14)
    every = listing(client, auth, pageSize=0)
    assert (len(every["items"]), every["pageSize"], every["page"]) == (14, 14, 1)
    fifty = listing(client, auth, pageSize=50)
    assert (len(fifty["items"]), fifty["pageSize"]) == (14, 50)


def test_page_size_zero_on_an_empty_list_has_one_empty_page(
    client: TestClient, auth: dict[str, str], world: dict[str, Any]
) -> None:
    empty = listing(client, auth, pageSize=0)
    assert (empty["items"], empty["pageSize"], empty["total"]) == ([], 1, 0)


@pytest.mark.parametrize("size", ["-1", "101", "todas"])
def test_page_size_out_of_range_is_refused(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], size: str
) -> None:
    response = client.get("/payables", params={"pageSize": size}, headers=auth)
    assert response.status_code == 422
    response = client.get("/receivables", params={"pageSize": size}, headers=auth)
    assert response.status_code == 422


def test_receivables_show_all_with_page_size_zero(
    client: TestClient, auth: dict[str, str], world: dict[str, Any]
) -> None:
    on = today().isoformat()
    for value in range(1, 15):
        response = client.post(
            "/receivables",
            json={
                "customerId": world["customer"].id,
                "categoryId": world["revenue"].id,
                "companyId": world["company"].id,
                "costCenterId": world["cost_center"].id,
                "description": f"Parcela {value}",
                "issueDate": on,
                "dueDate": on,
                "amount": f"{value}.00",
            },
            headers=auth,
        )
        assert response.status_code == 201, response.text
    params = {"mode": "tudo"}
    default = client.get("/receivables", params=params, headers=auth).json()
    assert (len(default["items"]), default["pageSize"]) == (12, 12)
    every = client.get("/receivables", params={**params, "pageSize": 0}, headers=auth).json()
    assert (len(every["items"]), every["pageSize"], every["total"]) == (14, 14, 14)


def test_the_list_needs_login(client: TestClient) -> None:
    assert client.get("/payables", params={"pageSize": 0}).status_code == 401
    assert client.get("/receivables", params={"pageSize": 0}).status_code == 401


# ---- Rateio: a parte do projeto procurado ----


def test_without_a_project_the_split_payable_is_one_line_with_the_whole_amount(
    client: TestClient, auth: dict[str, str], split: dict[str, Any]
) -> None:
    data = listing(client, auth)
    by_id = {item["id"]: item for item in data["items"]}
    shared = by_id[split["shared"]["id"]]
    assert shared["projectPart"] is None
    assert Decimal(shared["amount"]) == Decimal("10000.00")
    assert [a["code"] for a in shared["allocations"]] == ["1771", "1647", "1734"]
    assert Decimal(data["filteredAmount"]) == Decimal("10700.00")


def test_the_project_filter_shows_only_the_part_of_that_project(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    data = listing(client, auth, project=str(world["p1647"].id))
    (shared,) = data["items"]  # a conta separada do 1771 não entra
    assert shared["id"] == split["shared"]["id"]
    part = shared["projectPart"]
    assert part["projectIds"] == [world["p1647"].id]
    assert [Decimal(part[key]) for key in ("amount", "paid", "pending")] == [
        Decimal("3000.00"),
        Decimal("0"),
        Decimal("3000.00"),
    ]
    # a conta continua inteira: a baixa é de um pagamento só
    assert Decimal(shared["amount"]) == Decimal("10000.00")
    assert Decimal(data["filteredAmount"]) == Decimal("3000.00")
    assert Decimal(data["filteredPending"]) == Decimal("3000.00")
    assert Decimal(data["indicators"]["total"]["value"]) == Decimal("3000.00")


def test_separate_payables_of_the_same_project_are_never_joined(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    data = listing(client, auth, project=str(world["p1771"].id))
    by_id = {item["id"]: item for item in data["items"]}
    assert set(by_id) == {split["shared"]["id"], split["alone"]["id"]}
    assert by_id[split["alone"]["id"]]["projectPart"] is None  # conta de um projeto só: inteira
    assert Decimal(by_id[split["shared"]["id"]]["projectPart"]["amount"]) == Decimal("5000.00")
    assert Decimal(data["filteredAmount"]) == Decimal("5700.00")


def test_choosing_every_project_of_the_split_shows_the_whole_payable(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    every = ",".join(str(world[key].id) for key in ("p1771", "p1647", "p1734"))
    data = listing(client, auth, project=every)
    shared = next(item for item in data["items"] if item["id"] == split["shared"]["id"])
    assert shared["projectPart"] is None
    two = ",".join(str(world[key].id) for key in ("p1771", "p1734"))
    shared = next(
        item
        for item in listing(client, auth, project=two)["items"]
        if item["id"] == split["shared"]["id"]
    )
    assert sorted(shared["projectPart"]["projectIds"]) == sorted(
        [world["p1771"].id, world["p1734"].id]
    )
    assert Decimal(shared["projectPart"]["amount"]) == Decimal("7000.00")


@pytest.mark.parametrize("search", ["1647", "PRJ-1647", "prj 1647", " 1647 "])
def test_searching_the_project_number_also_shows_only_its_part(
    client: TestClient,
    auth: dict[str, str],
    world: dict[str, Any],
    split: dict[str, Any],
    search: str,
) -> None:
    (shared,) = listing(client, auth, search=search)["items"]
    assert shared["projectPart"]["projectIds"] == [world["p1647"].id]
    assert Decimal(shared["projectPart"]["amount"]) == Decimal("3000.00")


def test_a_search_that_is_not_a_project_number_keeps_the_whole_payable(
    client: TestClient, auth: dict[str, str], split: dict[str, Any]
) -> None:
    (shared,) = listing(client, auth, search="Folha de pagamento")["items"]
    assert shared["projectPart"] is None


def test_the_part_of_the_project_follows_the_payment(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    response = client.post(
        f"/payables/{split['shared']['id']}/payments",
        json={
            "paidOn": today().isoformat(),
            "amount": "5000.00",
            "bankAccountId": world["account"].id,
            "paymentMethodId": world["method"].id,
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text
    data = listing(client, auth, project=str(world["p1734"].id))
    part = data["items"][0]["projectPart"]
    # 20% do rateio: 1.000 dos 5.000 pagos
    assert (Decimal(part["paid"]), Decimal(part["pending"])) == (
        Decimal("1000.00"),
        Decimal("1000.00"),
    )
    assert Decimal(data["filteredPaid"]) == Decimal("1000.00")


def test_sorting_by_value_uses_the_part_of_the_project(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    # a conta inteira (10.000) viria depois dos 4.000; a parte do 1647 (3.000), antes
    single = create(client, auth, world, "4000.00", [("p1647", "4000.00")], "Só do 1647")
    data = listing(client, auth, project=str(world["p1647"].id), sort="valor")
    assert [item["id"] for item in data["items"]] == [split["shared"]["id"], single["id"]]


def test_sorting_by_project_uses_the_project_shown_on_the_line(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    # o rateio 1771/1647/1734 aparece como PRJ-1647: vem antes do 1700 (pelo 1771, viria depois)
    single = create(client, auth, world, "100.00", [("p1700", "100.00")], "Só do 1700")
    chosen = f"{world['p1647'].id},{world['p1700'].id}"
    data = listing(client, auth, project=chosen, sort="projeto")
    assert [item["id"] for item in data["items"]] == [split["shared"]["id"], single["id"]]


def test_export_takes_only_the_part_of_the_project(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    response = client.get(
        "/payables/export",
        params={"mode": "tudo", "project": str(world["p1647"].id)},
        headers=auth,
    )
    assert response.status_code == 200
    lines = response.text.lstrip("﻿").splitlines()
    assert "conta com rateio: só a parte do projeto procurado" in lines[0]
    (row,) = lines[2:]
    assert ";PRJ-1647 (rateio entre 3 projetos);" in row
    assert row.endswith(f";3.000,00;0,00;0,00;0,00;3.000,00;0,00;3.000,00;{split['shared']['id']}")


def test_the_project_report_keeps_the_same_shares(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    response = client.get("/reports/projects/1647", headers=auth)
    assert response.status_code == 200, response.text
    assert Decimal(response.json()["launched"]) == Decimal("3000.00")


@pytest.mark.parametrize(
    ("search", "code"),
    [
        ("1771", "1771"),
        ("PRJ-1771", "1771"),
        ("prj 1771", "1771"),
        ("Folha de pagamento", None),
        ("", None),
        (None, None),
        ("prj", None),
    ],
)
def test_searched_project_code(search: str | None, code: str | None) -> None:
    assert searched_project_code(search) == code


# ---- Centavos: cada parte fecha na linha, e as partes somam a conta ----

THREE = ("p1771", "p1647", "p1734")


def money(text: str) -> Decimal:
    return Decimal(text.replace(".", "").replace(",", "."))


@pytest.fixture
def cents(client: TestClient, auth: dict[str, str], world: dict[str, Any]) -> dict[str, Any]:
    """R$ 1.000,00 em 333,33 / 333,33 / 333,34, com IR de 15,03 e desconto de 10,03 (líquido
    974,94) e uma baixa parcial de 500,00: em cada parte sobra centavo."""
    payable = create(
        client,
        auth,
        world,
        "1000.00",
        [("p1771", "333.33"), ("p1647", "333.33"), ("p1734", "333.34")],
        "Nota com centavos",
        [
            {"kind": "imposto", "description": "IR", "amount": "15.03"},
            {"kind": "desconto", "description": "Pontualidade", "amount": "10.03"},
        ],
    )
    pay(client, auth, world, payable["id"], "500.00")
    return payable


def pay(
    client: TestClient,
    auth: dict[str, str],
    world: dict[str, Any],
    payable_id: int,
    amount: str,
    surcharge: str = "0",
) -> None:
    response = client.post(
        f"/payables/{payable_id}/payments",
        json={
            "paidOn": today().isoformat(),
            "amount": amount,
            "bankAccountId": world["account"].id,
            "paymentMethodId": world["method"].id,
            "surcharge": surcharge,
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text


def parts_of(client: TestClient, auth: dict[str, str], world: dict[str, Any]) -> list[Any]:
    return [
        listing(client, auth, project=str(world[project].id))["items"][0]["projectPart"]
        for project in THREE
    ]


def test_each_part_closes_on_its_line_and_the_parts_add_up_to_the_payable(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], cents: dict[str, Any]
) -> None:
    parts = parts_of(client, auth, world)
    for part in parts:
        # sem juros nas baixas: pago + pendente = valor, em cada linha
        assert Decimal(part["paid"]) + Decimal(part["pending"]) == Decimal(part["amount"])
    totals = [sum(Decimal(part[key]) for part in parts) for key in ("amount", "paid", "pending")]
    assert totals == [Decimal("974.94"), Decimal("500.00"), Decimal("474.94")]
    # o painel da seta: a parte de cada projeto no líquido, somando o líquido da conta
    (row,) = listing(client, auth)["items"]
    assert sum(Decimal(a["share"]) for a in row["allocations"]) == Decimal(row["amount"])
    shares = [Decimal(a["share"]) for a in row["allocations"]]
    assert shares == [Decimal(part["amount"]) for part in parts]


def test_with_interest_on_a_payment_the_pending_parts_still_add_up(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], cents: dict[str, Any]
) -> None:
    pay(client, auth, world, cents["id"], "100.00", surcharge="7.77")
    (row,) = listing(client, auth)["items"]
    parts = parts_of(client, auth, world)
    assert sum(Decimal(part["pending"]) for part in parts) == Decimal(row["pending"])
    assert sum(Decimal(part["paid"]) for part in parts) == Decimal("600.00")


def test_the_export_line_closes_and_matches_the_list_and_the_project_report(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], cents: dict[str, Any]
) -> None:
    principals = []
    for project, part in zip(THREE, parts_of(client, auth, world), strict=True):
        response = client.get(
            "/payables/export",
            params={"mode": "tudo", "project": str(world[project].id)},
            headers=auth,
        )
        assert response.status_code == 200
        (line,) = response.text.lstrip("\ufeff").splitlines()[2:]
        principal, additions, discounts, taxes, net, paid, pending = map(
            money, line.split(";")[-8:-1]
        )
        assert principal + additions - discounts - taxes == net
        assert [net, paid, pending] == [Decimal(part[k]) for k in ("amount", "paid", "pending")]
        principals.append(principal)
        report = client.get(f"/reports/projects/{world[project].code}", headers=auth).json()
        assert [Decimal(report[k]) for k in ("launched", "paid", "pending")] == [net, paid, pending]
    assert sum(principals) == Decimal("1000.00")


def test_print_takes_only_the_part_of_the_project(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], split: dict[str, Any]
) -> None:
    response = client.get(
        "/payables/print", params={"mode": "tudo", "project": str(world["p1647"].id)}, headers=auth
    )
    assert response.status_code == 200
    table = response.json()
    (row,) = table["rows"]
    assert row[4] == "PRJ-1647 (rateio entre 3 projetos)"
    assert row[6:] == ["3.000,00", "0,00", "3.000,00"]
    assert table["totals"][6:] == ["3.000,00", "0,00", "3.000,00"]
