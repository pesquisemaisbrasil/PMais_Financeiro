# ruff: noqa: F811  (as fixtures importadas de test_receipts são reusadas pelo nome)
"""Os projetos do P+ Connect em Cadastros (fase 6 da integração, parte 1, antecipada em 01/12;
ADR 0031).

O projeto do Connect com `company` entra na empresa daqui ligada a ela (`connectCompany`). Só o que
o próprio Connect criou aqui é atualizado: projeto daqui com o mesmo número e sem ligação nunca é
tocado. A busca periódica pede só o que mudou (`updatedSince`), porque criar projeto no Connect não
gera evento para o Financeiro. O Connect é sempre simulado.
"""

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from core import dispatcher
from models.project_ref import ProjectRef
from models.reference import BusinessUnit, Company, Customer, Project
from models.user import User
from services import connect_sync, records
from services.connect_gateway import ConnectProject
from tests.fakes import FakeConnect
from tests.test_payables import world  # noqa: F401
from tests.test_receipts import auth, connect  # noqa: F401

SYNC = "/finance/connect/projects/sync"
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def companies(db: Session) -> tuple[Company, Company]:
    pplus = Company(name="Pesquise Mais Ltda", nickname="PPlus", connectCompany="pesquisemais")
    ihea = Company(name="Instituto IHEA", nickname="IHEA")
    db.add_all([pplus, ihea])
    db.commit()
    return pplus, ihea


def project(pid: int, title: str, company: str | None, minutes: int = 0) -> ConnectProject:
    return ConnectProject(pid, title, 30, company, NOW + timedelta(minutes=minutes))


def test_the_connect_project_enters_the_linked_company_and_the_rest_waits(
    client: TestClient, db_session: Session, auth: dict[str, str], connect: FakeConnect
) -> None:
    pplus, ihea = companies(db_session)
    db_session.add(Project(code="13", title="Projeto antigo da Pesquise+", company_id=pplus.id))
    db_session.commit()
    connect.projects = [
        project(12, "Pesquisa de satisfação", "pesquisemais"),
        project(13, "Mesmo número de um projeto daqui", "pesquisemais"),
        project(14, "Da IHEA, ainda não ligada", "ihea"),
        project(15, "Projeto antigo do Connect", None),
    ]
    done = client.post(SYNC, headers=auth)
    assert done.status_code == 200, done.text
    assert done.json() == {
        "read": 4,
        "created": 1,
        "updated": 0,
        "withoutCompany": 1,
        "unmapped": 1,
        "clashes": 1,
        "mirror": 4,
    }
    db_session.expire_all()
    created = db_session.query(Project).filter_by(connect_project_id=12).one()
    assert (created.code, created.title, created.company_id, created.status) == (
        "12",
        "Pesquisa de satisfação",
        pplus.id,
        "em_andamento",
    )
    # o projeto daqui com o mesmo número não é tocado
    untouched = db_session.query(Project).filter_by(code="13").one()
    assert (untouched.title, untouched.connect_project_id) == ("Projeto antigo da Pesquise+", None)
    assert db_session.query(Project).count() == 2

    # ligada a IHEA, o projeto dela entra; o título do já ligado acompanha o Connect
    ihea.connectCompany = "ihea"
    db_session.commit()
    connect.projects[0] = project(12, "Pesquisa de satisfação · onda 2", "pesquisemais", 5)
    again = client.post(SYNC, headers=auth).json()
    assert (again["created"], again["updated"], again["unmapped"]) == (1, 1, 0)
    db_session.expire_all()
    assert db_session.query(Project).filter_by(connect_project_id=14).one().company_id == ihea.id
    assert db_session.query(Project).filter_by(connect_project_id=12).one().title == (
        "Pesquisa de satisfação · onda 2"
    )


def test_what_was_marked_here_stays_when_the_connect_changes_the_title(
    client: TestClient, db_session: Session, auth: dict[str, str], connect: FakeConnect
) -> None:
    companies(db_session)
    connect.projects = [project(12, "Pesquisa", "pesquisemais")]
    client.post(SYNC, headers=auth)
    row = db_session.query(Project).filter_by(connect_project_id=12).one()
    row.projectType = "Consumo"
    row.status = "encerrado"
    db_session.commit()
    connect.projects = [
        ConnectProject(12, "  Pesquisa · Serra Alta ", 30, "pesquisemais", NOW, status="active")
    ]
    client.post(SYNC, headers=auth)
    db_session.expire_all()
    row = db_session.query(Project).filter_by(connect_project_id=12).one()
    # nome sem espaço nas pontas e situação do Connect; o tipo marcado aqui fica (02/12)
    assert (row.title, row.projectType, row.status) == (
        "Pesquisa · Serra Alta",
        "Consumo",
        "em_andamento",
    )


def test_the_periodic_search_asks_only_for_what_changed_since_the_last_one(
    db_session: Session, connect: FakeConnect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dispatcher, "_last_full_read", None)
    companies(db_session)
    connect.projects = [project(12, "Primeiro", "pesquisemais")]
    first = dispatcher.sync_projects_once(connect, lambda: db_session, now=NOW)
    assert first is not None and first.created == 1
    # a primeira leitura é completa; a seguinte pede desde o último `updatedAt`, menos a margem
    connect.projects.append(project(20, "Criado agora no Connect", "pesquisemais", 30))
    later = NOW + timedelta(minutes=1)
    second = dispatcher.sync_projects_once(connect, lambda: db_session, now=later)
    assert second is not None and second.created == 1
    assert connect.projects_since == [None, NOW - connect_sync.SINCE_MARGIN]
    assert db_session.query(ProjectRef).filter_by(connect_project_id=20).one().connectUpdatedAt
    # um dia depois, a leitura volta a ser completa (o que ficou de fora entra quando a causa some)
    dispatcher.sync_projects_once(connect, lambda: db_session, now=NOW + timedelta(hours=25))
    assert connect.projects_since[-1] is None


def test_the_periodic_search_never_breaks_the_api(
    db_session: Session, connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    connect.down = True
    caplog.set_level(logging.WARNING)
    assert dispatcher.sync_projects_once(connect, lambda: db_session) is None
    assert db_session.query(Project).count() == 0
    # o Connect fora do ar é esperado: aviso curto, sem erro com traceback a cada rodada
    assert "Busca dos projetos do Connect adiada" in caplog.text
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_only_who_sees_every_company_brings_the_connect_projects(
    client: TestClient, db_session: Session, make_user: Callable[..., User], connect: FakeConnect
) -> None:
    from services.auth import create_access_token

    pplus, _ = companies(db_session)
    user = make_user(email="restrita@pesquisemais.com.br")
    user.companyAccessText = str(pplus.id)
    db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    assert client.post(SYNC, headers=headers).status_code == 403
    assert client.post(SYNC).status_code == 401
    connect.down = True
    admin = {"Authorization": f"Bearer {create_access_token(make_user(email='a@b.com').id)}"}
    down = client.post(SYNC, headers=admin)
    assert down.status_code == 503


def test_a_connect_company_is_linked_to_one_company_here_only(
    client: TestClient, db_session: Session, auth: dict[str, str]
) -> None:
    pplus, ihea = companies(db_session)
    body = {"name": ihea.name, "nickname": ihea.nickname, "connectCompany": "pesquisemais"}
    taken = client.patch(f"/records/companies/{ihea.id}", json=body, headers=auth)
    assert (taken.status_code, taken.json()["detail"]) == (
        409,
        "A Pesquise+ do P+ Connect já está ligada a outra empresa",
    )
    wrong = client.patch(
        f"/records/companies/{ihea.id}", json={**body, "connectCompany": "outra"}, headers=auth
    )
    assert wrong.status_code == 422
    ok = client.patch(
        f"/records/companies/{ihea.id}", json={**body, "connectCompany": "ihea"}, headers=auth
    )
    assert (ok.status_code, ok.json()["connectCompany"]) == (200, "ihea")
    listed = {
        row["id"]: row["connectCompany"]
        for row in client.get("/records/companies", headers=auth).json()
    }
    assert listed == {pplus.id: "pesquisemais", ihea.id: "ihea"}


# ---- O que vem do Connect não se altera aqui; o cadastro é completado aqui (02/12) ----


def test_the_connect_project_brings_what_it_has_and_says_where_it_came_from(
    client: TestClient,
    db_session: Session,
    auth: dict[str, str],
    connect: FakeConnect,
    world: dict[str, Any],
) -> None:
    world["company"].connectCompany = "pesquisemais"
    db_session.commit()
    connect.projects = [
        ConnectProject(
            12,
            "Pesquisa Telecom",
            45,
            "pesquisemais",
            NOW,
            code="PRJ-12",
            roc="1234",
            status="active",
            client_code="CLX",
            client_name="Cliente Exemplo",
            start_date=date(2026, 11, 3),
            finish_date=date(2026, 12, 15),
            value_per_interview=Decimal("40.00"),
            budget=Decimal("12000.00"),
        )
    ]
    assert client.post(SYNC, headers=auth).status_code == 200
    projects = client.get("/reference", headers=auth).json()["projects"]
    came = next(p for p in projects if p["connect"])
    assert (came["code"], came["title"], came["companyId"], came["status"]) == (
        "12",
        "Pesquisa Telecom",
        world["company"].id,
        "em_andamento",
    )
    assert {k: v for k, v in came["connect"].items() if k != "syncedAt"} == {
        "projectId": 12,
        "code": "PRJ-12",
        "roc": "1234",
        "status": "active",
        "company": "pesquisemais",
        "clientCode": "CLX",
        "clientName": "Cliente Exemplo",
        "startDate": "2026-11-03",
        "finishDate": "2026-12-15",
        "paymentTermDays": 45,
        "valuePerInterview": "40.00",
        "budget": "12000.00",
    }
    # o cadastrado aqui não tem `connect`
    assert next(p for p in projects if p["code"] == "1804")["connect"] is None


def test_the_connect_project_is_completed_here_without_changing_what_came_from_there(
    client: TestClient,
    db_session: Session,
    auth: dict[str, str],
    connect: FakeConnect,
    world: dict[str, Any],
) -> None:
    world["company"].connectCompany = "pesquisemais"
    customer = Customer(nickname="Cliente X", name="Cliente X Ltda")
    other = Company(name="Outra Ltda", nickname="Outra")
    db_session.add_all([customer, other])
    db_session.flush()
    other_unit = BusinessUnit(company_id=other.id, name="Matriz Outra")
    db_session.add(other_unit)
    db_session.commit()
    connect.projects = [project(12, "Pesquisa Telecom", "pesquisemais")]
    client.post(SYNC, headers=auth)
    row = db_session.query(Project).filter_by(connect_project_id=12).one()
    url = f"/projects/{row.id}"
    body = {
        "code": "12",
        "title": "Pesquisa Telecom",
        "hasIncentive": False,
        "unitId": world["unit"].id,
        "customerId": customer.id,
        "costCenterId": world["cost_center"].id,
    }

    # número e nome vêm do Connect: o que vier na edição não vale, e o salvar não trava por isso
    ignored = client.patch(url, json={**body, "title": "Outro nome", "code": "99"}, headers=auth)
    assert ignored.status_code == 200, ignored.text
    db_session.expire_all()
    kept = db_session.get(Project, row.id)
    assert kept is not None and (kept.code, kept.title) == ("12", "Pesquisa Telecom")
    wrong_unit = client.patch(url, json={**body, "unitId": other_unit.id}, headers=auth)
    assert (wrong_unit.status_code, wrong_unit.json()["detail"]) == (
        422,
        f"Escolha uma unidade da {world['company'].label}: "
        "o projeto vem do P+ Connect nessa empresa",
    )
    done = client.patch(url, json=body, headers=auth)
    assert done.status_code == 200, done.text
    deleted = client.delete(url, headers=auth)
    assert (deleted.status_code, deleted.json()["detail"]) == (409, records.CONNECT_NOT_DELETED)

    # o Connect muda o nome e encerra: o que veio de lá acompanha, o completado aqui fica
    connect.projects = [
        ConnectProject(12, "Pesquisa Telecom · onda 2", 30, "pesquisemais", NOW, status="finished")
    ]
    client.post(SYNC, headers=auth)
    db_session.expire_all()
    row = db_session.query(Project).filter_by(connect_project_id=12).one()
    assert (row.title, row.status, row.company_id) == (
        "Pesquisa Telecom · onda 2",
        "encerrado",
        world["company"].id,
    )
    assert (row.unit_id, row.customer_id, row.cost_center_id) == (
        world["unit"].id,
        customer.id,
        world["cost_center"].id,
    )


# ---- Revisão de 02/12 ----


def test_only_who_sees_every_company_links_a_company_to_the_connect(
    client: TestClient, db_session: Session, make_user: Callable[..., User], auth: dict[str, str]
) -> None:
    from models.reference import RecordEvent
    from services.auth import create_access_token

    _, ihea = companies(db_session)
    restricted = make_user(email="so-ihea@pesquisemais.com.br")
    restricted.companyAccessText = str(ihea.id)
    db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token(restricted.id)}"}
    body = {"name": ihea.name, "nickname": ihea.nickname, "connectCompany": "ihea"}
    refused = client.patch(f"/records/companies/{ihea.id}", json=body, headers=headers)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        records.CONNECT_LINK_ALL_COMPANIES,
    )
    # quem vê todas liga; fica no histórico da empresa
    done = client.patch(f"/records/companies/{ihea.id}", json=body, headers=auth)
    assert done.status_code == 200
    texts = [e.text for e in db_session.query(RecordEvent).filter_by(kind="companies")]
    assert "Ligou Instituto IHEA à IHEA do P+ Connect" in texts


def test_linking_a_company_makes_the_next_search_read_everything(
    client: TestClient, db_session: Session, auth: dict[str, str], connect: FakeConnect
) -> None:
    _, ihea = companies(db_session)
    connect.projects = [project(14, "Da IHEA", "ihea")]
    client.post(SYNC, headers=auth)
    assert db_session.query(Project).filter_by(connect_project_id=14).first() is None
    body = {"name": ihea.name, "nickname": ihea.nickname, "connectCompany": "ihea"}
    assert client.patch(f"/records/companies/{ihea.id}", json=body, headers=auth).status_code == 200
    db_session.expire_all()
    ref = db_session.query(ProjectRef).filter_by(connect_project_id=14).one()
    assert ref.connectUpdatedAt is None
    # a busca sem nada de novo no Connect agora lê tudo e traz o projeto da IHEA
    done = connect_sync.sync_projects(db_session, connect, incremental=True)
    assert done.created == 1
    assert connect.projects_since[-1] is None


def test_a_number_held_by_a_project_without_company_is_not_repeated(
    client: TestClient, db_session: Session, auth: dict[str, str], connect: FakeConnect
) -> None:
    companies(db_session)
    db_session.add(Project(code="12", title="Projeto sem empresa"))
    db_session.commit()
    connect.projects = [project(12, "Pesquisa", "pesquisemais")]
    assert client.post(SYNC, headers=auth).json()["clashes"] == 1
    assert db_session.query(Project).filter_by(code="12").count() == 1


def test_values_longer_than_the_columns_never_stop_the_search(
    db_session: Session, connect: FakeConnect
) -> None:
    companies(db_session)
    connect.projects = [
        ConnectProject(
            12,
            "Pesquisa",
            30,
            "pesquisemais",
            NOW,
            client_code="CLIENTE-0001-XYZ",
            client_name="C" * 300,
            roc="R" * 50,
        )
    ]
    connect_sync.sync_projects(db_session, connect)
    ref = db_session.query(ProjectRef).filter_by(connect_project_id=12).one()
    assert (len(ref.clientCode), len(ref.clientName), len(ref.roc)) == (10, 120, 30)


def test_two_searches_at_once_answer_that_one_already_ran(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def clash(*_: Any, **__: Any) -> None:
        raise connect_sync.SyncConflict

    monkeypatch.setattr(connect_sync, "sync_projects", clash)
    answer = client.post(SYNC, headers=auth)
    assert (answer.status_code, answer.json()["detail"]) == (
        409,
        "Outra atualização dos projetos acabou de rodar: tente de novo",
    )


def test_who_has_cadastros_blocked_does_not_bring_projects(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    from services.auth import create_access_token

    user = make_user(email="sem-cadastros@pesquisemais.com.br")
    user.blockedScreensText = "cadastros"
    db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    assert client.post(SYNC, headers=headers).status_code == 403
