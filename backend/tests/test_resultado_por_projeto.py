# ruff: noqa: F811  (as fixtures importadas de test_fluxo_de_caixa são reusadas pelo nome)
"""Resultado por projeto (Bruno, 10/12/2026): receita, custo, resultado e margem de cada projeto,
por competência, com a regra do DRE (spec relatorios-e-analises)."""

import io
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from models.payable import Payable
from models.reference import (
    BusinessUnit,
    Company,
    Customer,
    ExpenseCategory,
    ExpenseCategoryGroup,
    Project,
)
from services.auth import create_access_token
from services.payable import today
from tests.test_fluxo_de_caixa import auth, payable, receivable, world  # noqa: F401

PERIOD = {"start": "2026-09-01", "end": "2026-10-31"}


@pytest.fixture
def projects(db_session: Session, world: dict[str, Any]) -> dict[str, Any]:
    """O 1804 é da PPlus (Consumo SP, cliente Alfa); o 1790 é da IHEA (Saúde, cliente Beta)."""
    ihea = Company(name="IHEA")
    db_session.add(ihea)
    db_session.flush()
    health = BusinessUnit(company_id=ihea.id, name="Saúde")
    beta = Customer(nickname="Beta", name="Beta Consultoria Ltda")
    db_session.add_all([health, beta])
    db_session.flush()
    main = world["project"]
    main.company_id, main.unit_id, main.customer_id = (
        world["company"].id,
        world["unit"].id,
        world["customer"].id,
    )
    other = Project(
        code="1790", title="Hospitalar", company_id=ihea.id, unit_id=health.id, customer_id=beta.id
    )
    idle = Project(code="1700", title="Parado", company_id=world["company"].id)
    db_session.add_all([other, idle])
    db_session.commit()
    return {
        "main": main,
        "other": other,
        "idle": idle,
        "ihea": ihea,
        "health": health,
        "beta": beta,
    }


def results(client: TestClient, auth: dict[str, str], **params: Any) -> Any:
    response = client.get("/reports/project-result", params={**PERIOD, **params}, headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


def by_code(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["code"]: row for row in data["rows"]}


def launch(
    client: TestClient,
    auth: dict[str, str],
    world: dict[str, Any],
    p: dict[str, Any],
    db_session: Session,
) -> None:
    """Pelo valor líquido (Q39, como o Relatório do projeto).
    1804: receita de 5.000 − 100 de imposto retido = 4.900; custo de 300 + 50 de juros − 110 de
    INSS = 240, mais 600 (a parte dele no rateio) = 840.
    1790: receita de 1.000 e custo de 400 (parte do rateio) + 800 = 1.200, prejuízo."""
    due = today()

    def adjustment(kind: str, amount: str) -> dict[str, str]:
        return {"kind": kind, "description": "Teste", "amount": amount}

    receivable(
        client,
        auth,
        world,
        due,
        "5000.00",
        competence="2026-10",
        adjustments=[adjustment("imposto", "100.00")],
    )
    receivable(client, auth, world, due, "1000.00", competence="2026-09", projectId=p["other"].id)
    payable(
        client,
        auth,
        world,
        due,
        "300.00",
        competence="2026-10",
        adjustments=[adjustment("acrescimo", "50.00"), adjustment("imposto", "110.00")],
    )
    split = [
        {"projectId": p["main"].id, "amount": "600.00"},
        {"projectId": p["other"].id, "amount": "400.00"},
    ]
    payable(client, auth, world, due, "1000.00", competence="2026-09", allocations=split)
    # sem competência (o que veio do sistema antigo): vale o mês da emissão
    old = payable(
        client,
        auth,
        world,
        due,
        "800.00",
        issueDate="2026-10-05",
        allocations=[{"projectId": p["other"].id, "amount": "800.00"}],
    )
    db_session.get(Payable, old["id"]).competence = None
    db_session.commit()
    # fora: a provisão (estimativa), o mês fora do período, o cancelado e o excluído
    payable(
        client, auth, world, due, "999.00", type="provisao", supplierId=None, competence="2026-10"
    )
    payable(client, auth, world, due, "777.00", competence="2026-11")
    receivable(client, auth, world, due, "333.00", competence="2026-11")
    october = {"competence": "2026-10"}
    for path, title in (
        ("payables", payable(client, auth, world, due, "444.00", **october)),
        ("receivables", receivable(client, auth, world, due, "555.00", **october)),
    ):
        response = client.post(
            f"/{path}/{title['id']}/cancel", json={"reason": "Lançada errado"}, headers=auth
        )
        assert response.status_code == 200, response.text
    gone = payable(client, auth, world, due, "666.00", **october)
    response = client.post("/payables/batch/delete", json={"ids": [gone["id"]]}, headers=auth)
    assert response.status_code == 200, response.text
    gone = receivable(client, auth, world, due, "888.00", **october)
    assert client.delete(f"/receivables/{gone['id']}", headers=auth).status_code == 204
    # fora do resultado do DRE (ativo, empréstimo, aporte): pela conta ou pelo grupo dela
    loan = ExpenseCategory(code="3.99", name="Empréstimo", dreLine="fora")
    capital = ExpenseCategoryGroup(code="9999", name="Aportes", dreLine="fora")
    db_session.add_all([loan, capital])
    db_session.flush()
    contribution = ExpenseCategory(
        code="9.01", name="Aporte de sócio", kind="receita", group_id=capital.id
    )
    db_session.add(contribution)
    db_session.commit()
    payable(client, auth, world, due, "2000.00", categoryId=loan.id, **october)
    receivable(client, auth, world, due, "3000.00", categoryId=contribution.id, **october)


def test_each_project_with_revenue_cost_result_and_margin(
    client: TestClient,
    auth: dict[str, str],
    world: dict[str, Any],
    projects: dict[str, Any],
    db_session: Session,
) -> None:
    launch(client, auth, world, projects, db_session)

    data = results(client, auth)

    # o projeto sem movimento no período não aparece; o código é número: 1790 antes de 1804
    assert [row["code"] for row in data["rows"]] == ["1790", "1804"]
    rows = by_code(data)
    assert rows["1804"] == {
        "projectId": projects["main"].id,
        "code": "1804",
        "title": "Pesquisa",
        "company": "PPlus",
        "unit": "Consumo SP",
        "customer": "Alfa",
        "status": "em_andamento",
        "revenue": "4900.00",
        "cost": "840.00",
        "result": "4060.00",
        "margin": "0.8286",
    }
    assert (rows["1790"]["revenue"], rows["1790"]["cost"], rows["1790"]["result"]) == (
        "1000.00",
        "1200.00",
        "-200.00",
    )
    assert Decimal(rows["1790"]["margin"]) == Decimal("-0.2")
    total = {key: Decimal(value) for key, value in data["total"].items()}
    assert total == {
        "revenue": Decimal("5900"),
        "cost": Decimal("2040"),
        "result": Decimal("3860"),
        "margin": Decimal("0.6542"),
    }


def test_a_project_with_cost_and_no_revenue_has_no_margin(
    client: TestClient, auth: dict[str, str], world: dict[str, Any], projects: dict[str, Any]
) -> None:
    payable(client, auth, world, today(), "250.00", competence="2026-10")

    row = by_code(results(client, auth))["1804"]

    assert (row["revenue"], row["result"], row["margin"]) == ("0", "-250.00", None)


def test_filters_by_the_project_company_unit_customer_and_result(
    client: TestClient,
    auth: dict[str, str],
    world: dict[str, Any],
    projects: dict[str, Any],
    db_session: Session,
) -> None:
    launch(client, auth, world, projects, db_session)

    def codes(**params: Any) -> list[str]:
        return [row["code"] for row in results(client, auth, **params)["rows"]]

    assert codes(company=projects["ihea"].id) == ["1790"]
    assert codes(unit=world["unit"].id) == ["1804"]
    assert codes(customer=projects["beta"].id) == ["1790"]
    assert codes(result="lucro") == ["1804"]
    assert codes(result="prejuizo") == ["1790"]
    # o total é o dos projetos que ficaram
    assert results(client, auth, result="prejuizo")["total"]["result"] == "-200.00"
    assert codes(customer=999) == []


def test_who_sees_only_one_company_sees_only_its_projects(
    client: TestClient,
    auth: dict[str, str],
    world: dict[str, Any],
    projects: dict[str, Any],
    db_session: Session,
    make_user: Any,
) -> None:
    """A conta da PPlus rateada no 1790 (IHEA) não leva o projeto da IHEA para quem vê só a PPlus
    (ADR 0029, como no Relatório do projeto)."""
    launch(client, auth, world, projects, db_session)
    person = make_user(email="restrita@pesquisemais.com.br")
    person.companyAccessText = str(world["company"].id)
    db_session.commit()

    data = results(client, {"Authorization": f"Bearer {create_access_token(person.id)}"})

    assert [row["code"] for row in data["rows"]] == ["1804"]


def test_the_excel_has_the_filters_the_projects_and_the_total(
    client: TestClient,
    auth: dict[str, str],
    world: dict[str, Any],
    projects: dict[str, Any],
    db_session: Session,
) -> None:
    launch(client, auth, world, projects, db_session)

    response = client.get(
        "/reports/project-result/export",
        params={**PERIOD, "customer": projects["beta"].id, "result": "prejuizo"},
        headers=auth,
    )

    assert response.status_code == 200, response.text
    sheet = load_workbook(io.BytesIO(response.content)).active
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    assert rows[0][0] == (
        "Resultado por projeto, por competência · 01/09/2026 a 31/10/2026 · "
        "filtros: cliente=Beta, resultado=com prejuízo"
    )
    assert rows[1] == [
        "Projeto",
        "Empresa",
        "Unidade",
        "Cliente",
        "Receita",
        "Custo",
        "Resultado",
        "Margem",
    ]
    assert rows[2][:7] == ["PRJ-1790 · Hospitalar", "IHEA", "Saúde", "Beta", 1000, 1200, -200]
    assert rows[2][7] == pytest.approx(-0.2)
    assert rows[3][4:7] == [1000, 1200, -200]
    # a margem do total é a do total, como na tela
    assert rows[3][7] == pytest.approx(-0.2)


@pytest.mark.parametrize(
    ("params", "detail_message"),
    [
        ({"start": "2026-10-01", "end": "2026-09-30"}, "A data final vem antes da inicial"),
        ({"start": "2024-01-01", "end": "2026-10-31"}, "Escolha até 24 meses"),
    ],
)
def test_a_wrong_period_is_refused(
    client: TestClient, auth: dict[str, str], params: dict[str, str], detail_message: str
) -> None:
    response = client.get("/reports/project-result", params=params, headers=auth)

    assert response.status_code == 422
    assert response.json()["detail"] == detail_message


def test_a_filter_that_no_longer_exists_is_refused_in_the_excel(
    client: TestClient, auth: dict[str, str], world: dict[str, Any]
) -> None:
    response = client.get(
        "/reports/project-result/export", params={**PERIOD, "customer": 999}, headers=auth
    )

    assert response.status_code == 422
    assert (
        response.json()["detail"] == "O filtro de cliente não existe mais. Limpe e escolha de novo"
    )


def test_an_unknown_result_filter_is_refused(client: TestClient, auth: dict[str, str]) -> None:
    response = client.get(
        "/reports/project-result", params={**PERIOD, "result": "zero"}, headers=auth
    )

    assert response.status_code == 422
