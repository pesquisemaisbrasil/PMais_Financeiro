# ruff: noqa: F811  (as fixtures importadas são reusadas pelo nome)
"""Conferência do Connect (reunião com o financeiro de 03/12; decisões do Bruno de 04/12).

A folha do Connect não vira conta a pagar sozinha: cada lançamento (projeto × data de pagamento)
espera a aprovação do financeiro, que aprova o lançamento inteiro. O que não foi aprovado fica
esperando, e a correção feita no Connect muda o lançamento sozinha. O Connect é sempre simulado.
"""

import importlib.util
import itertools
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core import config
from core.permissions import REVIEW_NEEDS_ALL_COMPANIES
from main import app
from models.connect_payable_item import ConnectPayableItem
from models.payable import PayableEvent, PayablePayment
from models.period_closing import PeriodClosing
from models.reference import BankAccount, PaymentMethod
from models.user import User
from schemas.connect_contract import ProjectTeam, TeamMember
from services import connect_payroll, connect_review
from services.auth import create_access_token
from services.connect_gateway import (
    ConnectRefused,
    ConnectUnavailable,
    SimulatedConnect,
    get_connect,
)
from services.payable import today
from tests.fakes import FakeConnect
from tests.test_connect_payroll import (  # noqa: F401
    FIRST,
    SECOND,
    START,
    advance,
    connect,
    item,
    payables,
    sync,
    world,
)

URL = "/connect-review"
_emails = itertools.count(1)
MIGRATION = (
    Path(__file__).parents[1] / "alembic" / "versions" / "e3f5a7c9b1d4_conferencia_do_connect.py"
)


@pytest.fixture(autouse=True)
def payroll_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "CONNECT_PAYROLL_ENABLED", True)
    monkeypatch.setattr(config, "CONNECT_PAYROLL_FROM", START)


def nothing_approved(db: Session) -> bool:
    return (
        db.query(ConnectPayableItem).filter(ConnectPayableItem.approved_at.isnot(None)).count() == 0
    )


@pytest.fixture
def team(connect: FakeConnect) -> FakeConnect:
    connect.team = ProjectTeam(
        coordinator=TeamMember(name="Coordenadora Exemplo"),
        supervisors=[
            TeamMember(name="Supervisora Exemplo", responsible=True),
            TeamMember(name="Supervisor Exemplo", responsible=False),
        ],
    )
    return connect


@pytest.fixture
def api(connect: FakeConnect) -> Iterator[FakeConnect]:
    app.dependency_overrides[get_connect] = lambda: connect
    yield connect
    app.dependency_overrides.pop(get_connect, None)


def person(make_user: Callable[..., User], **kw: Any) -> tuple[User, dict[str, str]]:
    user = make_user(email=f"conferencia{next(_emails)}@x.com", **kw)
    return user, {"Authorization": f"Bearer {create_access_token(user.id)}"}


def launched(db: Session, connect: FakeConnect) -> None:
    """A folha de 01/01 (Ana com duas entrevistas e o adiantamento, Bruno com uma) e a de 08/01."""
    connect.payables = [
        item(1, 87, "40.00"),
        item(2, 87, "40.00", covered="20.00"),
        item(3, 91, "150.00"),
        item(4, 87, "40.00", due=SECOND),
    ]
    connect.advances = [advance(7, 87, "30.00")]
    sync(db, connect, incremental=False)


def detail_of(client: TestClient, auth: dict[str, str], due: date = FIRST) -> dict[str, Any]:
    answer = client.get(f"{URL}/12/{due.isoformat()}", headers=auth)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def approve(client: TestClient, auth: dict[str, str], seen: str, due: date = FIRST) -> Any:
    return client.post(
        f"{URL}/12/{due.isoformat()}/approve", json={"fingerprint": seen}, headers=auth
    )


def history(db: Session, payable_id: int) -> list[tuple[int | None, str]]:
    db.expire_all()
    rows = db.query(PayableEvent).filter_by(payable_id=payable_id).order_by(PayableEvent.id)
    return [(row.user_id, row.text) for row in rows]


def test_nothing_reaches_contas_a_pagar_before_the_approval(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    sync(db_session, team)  # outras rodadas da folha não mudam nada
    assert payables(db_session) == {}
    _, auth = person(make_user)
    listed = client.get(URL, headers=auth)
    assert listed.status_code == 200
    body = listed.json()
    assert body["ready"] is True
    assert [(i["dueOn"], i["situation"]) for i in body["items"]] == [
        ("2027-01-01", "nova"),
        ("2027-01-08", "nova"),
    ]
    first = body["items"][0]
    assert (first["projectCode"], first["projectTitle"], first["companyName"]) == (
        "12",
        "Pesquisa de satisfação",
        "Pesquise Mais Ltda",
    )
    # o que a conta é em Contas a pagar (pedido do Bruno, 09/12)
    assert first["description"] == "Entrevistadores do Connect · 12 Pesquisa de satisfação"
    assert (first["people"], first["interviews"], first["advances"]) == (2, 3, 1)
    assert (first["amount"], first["pendingAmount"], first["pendingItems"]) == (
        "240.00",
        "240.00",
        4,
    )
    assert (first["payableId"], first["blocked"], first["firstLaunchedOn"]) == (
        None,
        None,
        "2026-12-01",
    )


def test_the_detail_shows_people_invoices_and_the_supervision_read_now(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    assert seen["connectAvailable"] is True
    assert seen["supervision"] == {
        "coordinator": "Coordenadora Exemplo",
        "supervisors": [
            {"name": "Supervisora Exemplo", "responsible": True},
            {"name": "Supervisor Exemplo", "responsible": False},
        ],
    }
    assert [
        (
            p["interviewerId"],
            p["name"],
            p["interviews"],
            p["interviewsAmount"],
            p["advanceAmount"],
            p["amount"],
            p["document"],
            p["invoice"],
            p["situation"],
        )
        for p in seen["peopleLines"]
    ] == [
        (87, "Ana Exemplo", 2, "60.00", "30.00", "90.00", "NF", "Recebida", "nova"),
        (91, "Bruno Exemplo", 1, "150.00", "0.00", "150.00", "NF", "Pendente", "nova"),
    ]
    assert seen["heldAdvances"] == 0
    # como o lançamento entra em Contas a pagar: competência = o mês da entrevista mais antiga
    assert seen["account"] == {
        "description": "Entrevistadores do Connect · 12 Pesquisa de satisfação",
        "category": "006.047 Ps_Entrevistador",
        "paymentMethod": "PIX",
        "unit": "Consumo",
        "costCenter": " ".join(
            part for part in (world["center"].code, world["center"].name) if part
        ),
        "competence": "2026-12",
    }
    assert team.teams_read == [12]
    # os nomes passam só pela resposta: nada no log
    assert "Exemplo" not in caplog.text


def test_approving_the_whole_launch_creates_the_payable_with_who_approved(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    launched(db_session, team)
    user, auth = person(make_user)
    seen = detail_of(client, auth)
    answer = approve(client, auth, seen["fingerprint"])
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["amount"], body["people"], body["dueOn"]) == ("240.00", 2, "2027-01-01")
    found = payables(db_session)
    assert sorted(found) == [FIRST]  # 08/01 continua esperando
    payable = found[FIRST]
    assert payable.id == body["payableId"]
    assert (payable.amount, payable.payeeName, payable.origin) == (
        Decimal("240.00"),
        "2 entrevistadores",
        "connect",
    )
    assert {i.name for i in payable.items} == {"Ana Exemplo", "Bruno Exemplo"}
    assert sorted((i.connect_interviewer_id, i.documentType, i.amount) for i in payable.items) == [
        (87, "Adiantamento", Decimal("30.00")),
        (87, "NF", Decimal("60.00")),
        (91, "NF", Decimal("150.00")),
    ]
    assert history(db_session, payable.id) == [
        (user.id, "Aprovada na Conferência do Connect: 2 entrevistadores, R$ 240,00")
    ]
    rows = db_session.query(ConnectPayableItem).filter(ConnectPayableItem.dueOn == FIRST).all()
    assert {(r.approved_by_id, r.approved_amount == r.amount) for r in rows} == {(user.id, True)}
    listed = client.get(URL, headers=auth).json()["items"]
    assert [i["dueOn"] for i in listed] == ["2027-01-08"]
    # a próxima rodada da folha mantém a conta
    sync(db_session, team)
    assert payables(db_session)[FIRST].amount == Decimal("240.00")
    assert "Exemplo" not in caplog.text
    assert "aprovado pelo usuário" in caplog.text


def test_approving_twice_or_an_unknown_launch_is_not_found(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    assert approve(client, auth, seen["fingerprint"]).status_code == 200
    again = approve(client, auth, seen["fingerprint"])
    assert (again.status_code, again.json()["detail"]) == (404, connect_review.NOT_FOUND)
    assert client.get(f"{URL}/12/2027-01-01", headers=auth).status_code == 404
    assert client.get(f"{URL}/99/2027-01-01", headers=auth).status_code == 404
    assert client.get(f"{URL}/12/2027-02-30", headers=auth).status_code == 422
    assert len(history(db_session, payables(db_session)[FIRST].id)) == 1


def test_a_launch_that_changed_since_it_was_opened_is_not_approved(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    # a supervisora corrigiu o valor de Bruno no Connect enquanto a tela estava aberta
    team.payables[2] = item(3, 91, "120.00", minutes=5)
    sync(db_session, team)
    refused = approve(client, auth, seen["fingerprint"])
    assert (refused.status_code, refused.json()["detail"]) == (409, connect_review.CHANGED)
    assert payables(db_session) == {}
    assert (
        db_session.query(ConnectPayableItem)
        .filter(ConnectPayableItem.approved_at.isnot(None))
        .count()
        == 0
    )
    fresh = detail_of(client, auth)
    assert fresh["amount"] == "210.00"
    assert approve(client, auth, fresh["fingerprint"]).status_code == 200
    assert payables(db_session)[FIRST].amount == Decimal("210.00")


def test_what_changes_in_the_connect_after_the_approval_waits_and_the_rest_stays(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    first_user, auth = person(make_user)
    assert approve(client, auth, detail_of(client, auth)["fingerprint"]).status_code == 200
    # Bruno teve o valor corrigido e Carla entrou na folha do mesmo dia
    team.payables[2] = item(3, 91, "120.00", minutes=5)
    team.payables.append(item(9, 100, "70.00", minutes=5))
    sync(db_session, team)
    payable = payables(db_session)[FIRST]
    # só o que foi aprovado e não mudou continua na conta
    assert (payable.amount, payable.payeeName) == (Decimal("90.00"), "1 entrevistador")
    # o histórico diz que o que saiu espera a conferência (Bruno, R$ 120, e Carla, R$ 70)
    assert history(db_session, payable.id)[-1] == (
        None,
        "Mudou no P+ Connect: R$ 240,00 → R$ 90,00; R$ 190,00 espera a Conferência do Connect",
    )
    listed = client.get(URL, headers=auth).json()["items"]
    waiting = next(i for i in listed if i["dueOn"] == "2027-01-01")
    assert (waiting["situation"], waiting["amount"], waiting["pendingAmount"]) == (
        "mudou",
        "280.00",
        "190.00",
    )
    assert waiting["payableId"] == payable.id
    second_user, auth = person(make_user)
    # a conta já existe: a descrição e a competência são as dela
    payable.competence = "2026-11"
    db_session.commit()
    seen = detail_of(client, auth)
    assert (seen["account"]["description"], seen["account"]["competence"]) == (
        payable.description,
        "2026-11",
    )
    assert {p["interviewerId"]: p["situation"] for p in seen["peopleLines"]} == {
        87: "aprovada",
        91: "mudou",
        100: "nova",
    }
    assert approve(client, auth, seen["fingerprint"]).status_code == 200
    payable = payables(db_session)[FIRST]
    assert (payable.amount, payable.payeeName) == (Decimal("280.00"), "3 entrevistadores")
    assert history(db_session, payable.id)[-1] == (
        second_user.id,
        "Aprovada na Conferência do Connect: R$ 90,00 → R$ 280,00",
    )
    # quem aprovou antes continua registrado nos itens que não mudaram
    ana = db_session.query(ConnectPayableItem).filter_by(connect_interview_id=1).one()
    assert ana.approved_by_id == first_user.id


def test_a_returned_interview_leaves_the_payable_at_once(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    assert approve(client, auth, detail_of(client, auth)["fingerprint"]).status_code == 200
    team.payables[2] = item(3, 91, "150.00", status="removed", minutes=5)
    sync(db_session, team)
    assert payables(db_session)[FIRST].amount == Decimal("90.00")
    # nada novo para conferir: o que saiu não espera aprovação
    assert [i["dueOn"] for i in client.get(URL, headers=auth).json()["items"]] == ["2027-01-08"]


def test_without_the_connect_the_detail_shows_numbers_and_nothing_is_approved(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    team.down = True
    seen = detail_of(client, auth)
    assert (seen["connectAvailable"], seen["supervision"]) == (False, None)
    assert {(p["name"], p["document"]) for p in seen["peopleLines"]} == {(None, None)}
    refused = approve(client, auth, seen["fingerprint"])
    assert (refused.status_code, refused.json()["detail"]) == (503, connect_review.CONNECT_DOWN)
    assert payables(db_session) == {}
    assert (
        db_session.query(ConnectPayableItem)
        .filter(ConnectPayableItem.approved_at.isnot(None))
        .count()
        == 0
    )


def test_a_payable_with_a_payment_or_a_closed_month_blocks_the_approval(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    user, auth = person(make_user)
    assert approve(client, auth, detail_of(client, auth)["fingerprint"]).status_code == 200
    payable = payables(db_session)[FIRST]
    account = BankAccount(company_id=world["company"].id, name="Conta Exemplo")
    db_session.add(account)
    db_session.flush()
    db_session.add(
        PayablePayment(
            payable_id=payable.id,
            amount=Decimal("90.00"),
            paidOn=date(2026, 12, 3),
            bank_account_id=account.id,
            payment_method_id=world["method"].id,
            created_by_user_id=user.id,
        )
    )
    db_session.commit()
    team.payables.append(item(9, 100, "70.00", minutes=5))
    sync(db_session, team)
    waiting = client.get(URL, headers=auth).json()["items"][0]
    assert (waiting["dueOn"], waiting["blocked"]) == ("2027-01-01", connect_review.FROZEN)
    refused = approve(client, auth, detail_of(client, auth)["fingerprint"])
    assert (refused.status_code, refused.json()["detail"]) == (409, connect_review.FROZEN)
    # conta nova num mês fechado também não entra
    month = today().strftime("%Y-%m")
    db_session.add(PeriodClosing(company_id=world["company"].id, month=month, closed_by_id=user.id))
    db_session.commit()
    second = detail_of(client, auth, SECOND)
    assert second["blocked"] == connect_review.CLOSED
    refused = approve(client, auth, second["fingerprint"], SECOND)
    assert (refused.status_code, refused.json()["detail"]) == (409, connect_review.CLOSED)
    assert SECOND not in payables(db_session)


def test_only_ready_projects_and_released_advances_are_listed(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    # Ana tem entrevista de antes do corte sem baixa: o adiantamento dela espera (Q79)
    team.payables = [
        item(1, 87, "40.00"),
        item(5, 87, "40.00", launched=datetime(2026, 11, 20, tzinfo=UTC)),
    ]
    team.advances = [advance(7, 87, "30.00")]
    sync(db_session, team, incremental=False)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    assert (seen["amount"], seen["heldAdvances"], seen["advances"]) == ("40.00", 1, 0)
    # projeto sem unidade não entra na conferência, como não entra na folha
    world["project"].unit_id = None
    db_session.commit()
    assert client.get(URL, headers=auth).json()["items"] == []


@pytest.mark.parametrize("setting", ["CONNECT_PAYROLL_FROM", "CONNECT_PAYROLL_ENABLED"])
def test_with_the_payroll_off_nothing_is_listed_or_approved(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
    setting: str,
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    # sem o dia de corte, ou com a folha desligada (a virada voltou atrás): o espelho para de
    # seguir o Connect, e aprovar o que ficou nele pagaria em dobro com o sistema antigo
    monkeypatch.setattr(config, setting, None if setting == "CONNECT_PAYROLL_FROM" else False)
    assert client.get(URL, headers=auth).json() == {"ready": False, "items": []}
    refused = approve(client, auth, seen["fingerprint"])
    assert (refused.status_code, refused.json()["detail"]) == (409, connect_review.PAYROLL_OFF)
    attention = client.get("/home", headers=auth).json()["attention"]
    assert all(a["kind"] != "conferencia-connect" for a in attention)
    assert payables(db_session) == {} and nothing_approved(db_session)


def test_a_project_that_stopped_being_ready_is_refused_with_the_reason(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    # encerrado (ou sem unidade) depois que a tela abriu: a recusa diz por quê, não "já aprovado"
    world["project"].unit_id = None
    db_session.commit()
    for answer in (
        approve(client, auth, seen["fingerprint"]),
        client.get(f"{URL}/12/2027-01-01", headers=auth),
    ):
        assert (answer.status_code, answer.json()["detail"]) == (409, connect_review.NOT_READY)
    assert payables(db_session) == {} and nothing_approved(db_session)


def test_without_the_team_the_approval_still_goes(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launched(db_session, team)

    def no_team(connect_project_id: int) -> ProjectTeam | None:
        raise ConnectUnavailable

    # só a rota do detalhe do projeto falhou: nomes e notas chegaram
    monkeypatch.setattr(team, "project_team", no_team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    assert (seen["connectAvailable"], seen["teamAvailable"], seen["supervision"]) == (
        True,
        False,
        None,
    )
    assert {p["name"] for p in seen["peopleLines"]} == {"Ana Exemplo", "Bruno Exemplo"}
    assert approve(client, auth, seen["fingerprint"]).status_code == 200


def test_a_refusal_of_the_connect_is_not_called_an_outage(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)

    def refused_names(ids: list[int]) -> dict[int, str]:
        raise ConnectRefused("forbidden")

    monkeypatch.setattr(team, "interviewer_names", refused_names)
    refused = approve(client, auth, seen["fingerprint"])
    assert (refused.status_code, refused.json()["detail"]) == (409, connect_review.REFUSED)
    assert payables(db_session) == {} and nothing_approved(db_session)


def test_a_change_while_the_connect_is_read_is_caught_after_the_lock(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    names = team.interviewer_names
    raced: list[bool] = []

    def racing(ids: list[int]) -> dict[int, str]:
        # a rodada da folha grava a correção do Connect enquanto a aprovação lê os nomes
        if not raced:
            raced.append(True)
            team.payables[2] = item(3, 91, "120.00", minutes=5)
            sync(db_session, team)
        return names(ids)

    monkeypatch.setattr(team, "interviewer_names", racing)
    refused = approve(client, auth, seen["fingerprint"])
    assert raced == [True]
    assert (refused.status_code, refused.json()["detail"]) == (409, connect_review.CHANGED)
    assert payables(db_session) == {} and nothing_approved(db_session)


@pytest.mark.parametrize(
    ("rebuild", "status", "detail"),
    [
        # a rodada da folha criou a mesma conta ao mesmo tempo
        ("integrity", 409, connect_review.RETRY),
        # a conta não entrou (o mês fechou, ou uma baixa chegou no meio): nada fica aprovado
        ("nothing", 409, connect_review.CLOSED),
    ],
)
def test_the_approval_never_leaves_items_approved_outside_a_payable(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
    rebuild: str,
    status: int,
    detail: str,
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)

    def broken(db: Session, **kw: Any) -> connect_payroll.PayrollSync:
        if rebuild == "integrity":
            raise IntegrityError("INSERT INTO payables", {}, Exception("duplicate key"))
        return connect_payroll.PayrollSync()

    monkeypatch.setattr(connect_payroll, "rebuild_project", broken)
    refused = approve(client, auth, seen["fingerprint"])
    assert (refused.status_code, refused.json()["detail"]) == (status, detail)
    assert payables(db_session) == {} and nothing_approved(db_session)


def test_another_due_date_in_the_connect_waits_for_a_new_approval(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    assert approve(client, auth, detail_of(client, auth)["fingerprint"]).status_code == 200
    # a entrevista 1 de Ana (R$ 40) passou de 01/01 para 08/01 no Connect
    team.payables[0] = item(1, 87, "40.00", due=SECOND, minutes=5)
    sync(db_session, team)
    found = payables(db_session)
    assert found[FIRST].amount == Decimal("200.00")
    assert SECOND not in found  # 08/01 nunca foi aprovado: nada de conta sozinha
    second = next(
        i for i in client.get(URL, headers=auth).json()["items"] if i["dueOn"] == "2027-01-08"
    )
    assert (second["situation"], second["amount"], second["pendingAmount"]) == (
        "mudou",
        "80.00",
        "80.00",
    )
    seen = detail_of(client, auth, SECOND)
    assert approve(client, auth, seen["fingerprint"], SECOND).status_code == 200
    assert payables(db_session)[SECOND].amount == Decimal("80.00")


def test_without_the_account_plan_the_approval_says_what_is_missing(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    seen = detail_of(client, auth)
    world["category"].active = False
    db_session.commit()
    # o detalhe diz que o plano de contas da folha falta
    assert detail_of(client, auth)["account"]["category"] is None
    refused = approve(client, auth, seen["fingerprint"])
    assert (refused.status_code, refused.json()["detail"]) == (409, connect_review.NO_REFS)
    assert (
        db_session.query(ConnectPayableItem)
        .filter(ConnectPayableItem.approved_at.isnot(None))
        .count()
        == 0
    )


def test_who_cannot_use_the_review(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    assert client.get(URL).status_code == 401
    assert (
        client.post(f"{URL}/12/2027-01-01/approve", json={"fingerprint": "x" * 32}).status_code
        == 401
    )
    blocked, auth = person(make_user)
    blocked.blockedScreensText = "conferencia-connect"
    db_session.commit()
    for answer in (
        client.get(URL, headers=auth),
        client.get(f"{URL}/12/2027-01-01", headers=auth),
        client.post(f"{URL}/12/2027-01-01/approve", json={"fingerprint": "x" * 32}, headers=auth),
    ):
        assert answer.status_code == 403
        assert (
            answer.json()["detail"]
            == "Esta tela não está liberada para você. Fale com o administrador."
        )
    scoped, auth = person(make_user)
    scoped.companyAccessText = str(world["company"].id)
    db_session.commit()
    for answer in (
        client.get(URL, headers=auth),
        client.post(f"{URL}/12/2027-01-01/approve", json={"fingerprint": "x" * 32}, headers=auth),
    ):
        assert (answer.status_code, answer.json()["detail"]) == (403, REVIEW_NEEDS_ALL_COMPANIES)
    assert payables(db_session) == {} and nothing_approved(db_session)
    short, auth = person(make_user)
    assert (
        client.post(
            f"{URL}/12/2027-01-01/approve", json={"fingerprint": "x"}, headers=auth
        ).status_code
        == 422
    )


def test_the_home_screen_says_how_many_launches_wait(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    team: FakeConnect,
    api: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    launched(db_session, team)
    _, auth = person(make_user)
    attention = client.get("/home", headers=auth).json()["attention"]
    waiting = next(a for a in attention if a["kind"] == "conferencia-connect")
    assert waiting == {
        "kind": "conferencia-connect",
        "title": "2 lançamentos do Connect esperando aprovação",
        "text": "R$ 280,00 · confira antes de Contas a pagar",
        "link": "/conferencia-connect?modo=tudo",
        "action": "Conferir",
    }
    # quem vê só algumas empresas não usa a conferência, e o aviso não aparece
    scoped, auth = person(make_user)
    scoped.companyAccessText = str(world["company"].id)
    db_session.commit()
    attention = client.get("/home", headers=auth).json()["attention"]
    assert all(a["kind"] != "conferencia-connect" for a in attention)
    # nem para quem tem a tela bloqueada: o servidor não manda (o aviso levaria a "Tela não
    # liberada"), e o mesmo vale para os avisos de outras telas bloqueadas
    assert approve(client, auth, "x" * 32).status_code == 403
    blocked, auth = person(make_user)
    blocked.blockedScreensText = "conferencia-connect,contas-a-pagar"
    db_session.commit()
    attention = client.get("/home", headers=auth).json()["attention"]
    assert attention == []


def test_the_simulated_connect_has_a_fictitious_team() -> None:
    team = SimulatedConnect().project_team(1804)
    assert team is not None and team.coordinator is not None
    assert [m.responsible for m in team.supervisors] == [True, False]


def test_the_migration_approves_only_what_is_already_in_a_live_payable() -> None:
    spec = importlib.util.spec_from_file_location("conferencia_do_connect", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for statement in (
            "CREATE TABLE project_refs (id INTEGER, connect_project_id INTEGER)",
            'CREATE TABLE payables (id INTEGER, origin TEXT, "importKey" TEXT, "dueDate" DATE, '
            '"deletedAt" TIMESTAMP, "canceledAt" TIMESTAMP)',
            "CREATE TABLE payable_items (payable_id INTEGER, connect_interviewer_id INTEGER, "
            '"documentType" TEXT, amount NUMERIC)',
            "CREATE TABLE connect_payable_items (id INTEGER, project_ref_id INTEGER, kind TEXT, "
            'connect_interviewer_id INTEGER, amount NUMERIC, "dueOn" DATE, status TEXT, '
            "approved_amount NUMERIC, approved_due DATE, approved_at TIMESTAMP)",
            "INSERT INTO project_refs VALUES (1, 12), (2, 13), (3, 14)",
            "INSERT INTO payables VALUES "
            "(10, 'connect', 'connect:12:2027-01-01', '2027-01-01', NULL, NULL), "
            "(11, 'connect', 'connect:12:2027-01-08', '2027-01-08', NULL, '2026-12-05'), "
            "(12, 'connect', 'connect:13:2027-01-01', '2027-01-01', '2026-12-05', NULL), "
            "(13, 'connect', 'connect:14:2027-01-01', '2027-01-01', NULL, NULL)",
            "INSERT INTO payable_items VALUES (10, 87, 'NF', 40), (10, 91, 'Adiantamento', 30), "
            "(11, 87, 'NF', 40), (12, 87, 'NF', 40), (13, 87, 'NF', 40)",
            "INSERT INTO connect_payable_items (id, project_ref_id, kind, connect_interviewer_id, "
            'amount, "dueOn", status) VALUES '
            # na conta viva: aprovados
            "(1, 1, 'entrevista', 87, 40, '2027-01-01', 'a_pagar'), "
            "(2, 1, 'adiantamento', 91, 30, '2027-01-01', 'a_pagar'), "
            # a mesma pessoa, mas a linha da conta é de entrevista
            "(3, 1, 'adiantamento', 87, 30, '2027-01-01', 'a_pagar'), "
            # fora da conta, conta cancelada, conta apagada, já pago: esperam ou ficam como estão
            "(4, 1, 'entrevista', 100, 40, '2027-01-01', 'a_pagar'), "
            "(5, 1, 'entrevista', 87, 40, '2027-01-08', 'a_pagar'), "
            "(6, 2, 'entrevista', 87, 40, '2027-01-01', 'a_pagar'), "
            "(7, 1, 'entrevista', 87, 40, '2027-01-01', 'pago'), "
            # a linha da conta (R$ 40) não soma o que a pessoa tem a pagar (R$ 65): entrou um
            # item depois da última rodada ou da baixa, e os dois esperam a conferência
            "(8, 3, 'entrevista', 87, 40, '2027-01-01', 'a_pagar'), "
            "(9, 3, 'entrevista', 87, 25, '2027-01-01', 'a_pagar')",
        ):
            conn.execute(sa.text(statement))
        conn.execute(sa.text(migration.ALREADY_IN_A_PAYABLE))
        rows = conn.execute(
            sa.text(
                "SELECT id, approved_amount, approved_due, approved_at IS NOT NULL "
                "FROM connect_payable_items ORDER BY id"
            )
        ).all()
    assert [(r[0], r[3]) for r in rows] == [
        (1, 1),
        (2, 1),
        (3, 0),
        (4, 0),
        (5, 0),
        (6, 0),
        (7, 0),
        (8, 0),
        (9, 0),
    ]
    assert (rows[0][1], str(rows[0][2])) == (40, "2027-01-01")


def test_the_pix_method_is_found_whatever_the_case_and_the_exact_name_wins(
    db_session: Session, world: dict[str, Any]
) -> None:
    world["method"].name = "Pix"
    db_session.commit()
    refs = connect_payroll.payroll_refs(db_session)
    assert refs is not None and refs[1].name == "Pix"
    db_session.add(PaymentMethod(name="PIX"))
    db_session.commit()
    refs = connect_payroll.payroll_refs(db_session)
    assert refs is not None and refs[1].name == "PIX"
