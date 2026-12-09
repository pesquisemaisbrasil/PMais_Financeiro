"""A folha do Connect em Contas a pagar (pedido do Bruno de 03/12, `services/connect_payroll.py`).

Cada projeto do Connect ligado a um projeto de Cadastros vira um lançamento agrupado "Do Connect"
por data de pagamento, com uma linha por pessoa. O Connect é sempre simulado.
"""

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.orm import Session

from core import dispatcher
from models.connect_payable_item import ConnectPayableItem
from models.payable import Payable, PayablePayment
from models.period_closing import PeriodClosing
from models.project_ref import ProjectRef
from models.reference import (
    BankAccount,
    BusinessUnit,
    Company,
    CostCenter,
    ExpenseCategory,
    PaymentMethod,
    Project,
)
from models.user import User
from services import connect_payroll, connect_sync
from services import payable as payable_service
from services.connect_gateway import ConnectAdvance, ConnectPayable, ConnectUnavailable
from tests.fakes import FakeConnect

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
FIRST = date(2027, 1, 1)
SECOND = date(2027, 1, 8)


START = date(2026, 12, 1)  # CONNECT_PAYROLL_FROM dos testes

# como a conta segue o espelho, com todo lançamento já aprovado na Conferência do Connect
pytestmark = pytest.mark.usefixtures("everything_approved")


def sync(db: Session, connect: FakeConnect, **kw: Any) -> connect_payroll.PayrollSync:
    return connect_payroll.sync_payroll(db, connect, launched_from=START, **kw)


def item(
    interview: int,
    person: int,
    amount: str,
    due: date = FIRST,
    status: str = "to_pay",
    covered: str = "0.00",
    minutes: int = 0,
    launched: datetime = datetime(2026, 12, 2, tzinfo=UTC),
) -> ConnectPayable:
    return ConnectPayable(
        interview_id=interview,
        interviewer_id=person,
        project_id=12,
        amount=Decimal(amount),
        launched_at=launched,
        due_on=due,
        status=status,
        paid_on=date(2026, 11, 30) if status == "paid" else None,
        updated_at=NOW + timedelta(minutes=minutes),
        advance_covered=Decimal(covered),
    )


@pytest.fixture
def world(db_session: Session) -> dict[str, Any]:
    company = Company(name="Pesquise Mais Ltda")
    db_session.add(company)
    db_session.flush()
    unit = BusinessUnit(company_id=company.id, name="Consumo")
    center = CostCenter(name="Campo")
    category = ExpenseCategory(code="006.047", name="Ps_Entrevistador")
    method = PaymentMethod(name="PIX")
    db_session.add_all([unit, center, category, method])
    db_session.flush()
    project = Project(
        code="12",
        title="Pesquisa de satisfação",
        company_id=company.id,
        connect_project_id=12,
        unit_id=unit.id,
        cost_center_id=center.id,
    )
    ref = ProjectRef(connect_project_id=12, title="Pesquisa de satisfação", paymentTermDays=30)
    db_session.add_all([project, ref])
    db_session.commit()
    return {"company": company, "unit": unit, "center": center, "category": category,
            "method": method, "project": project, "ref": ref}  # fmt: skip


@pytest.fixture
def connect() -> FakeConnect:
    return FakeConnect(
        names={87: "Ana Exemplo", 91: "Bruno Exemplo", 100: "Carla Exemplo"},
        fiscal={87: ("NF", "received"), 91: ("NF", "pending"), 100: ("RPA", None)},
    )


def payables(db: Session) -> dict[date, Payable]:
    db.expire_all()
    return {p.dueDate: p for p in db.query(Payable).filter_by(origin="connect")}


def people(payable: Payable) -> dict[int, tuple[str, str, str, str | None]]:
    return {
        i.connect_interviewer_id: (i.name, str(i.amount), i.documentType, i.invoiceStatus)
        for i in payable.items
    }


def test_the_payroll_becomes_one_grouped_payable_per_project_and_due_date(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [
        item(1, 87, "40.00"),
        item(2, 87, "40.00", covered="20.00"),  # o adiantamento já pagou metade
        item(3, 91, "150.00"),
        item(4, 87, "40.00", due=SECOND),
        item(5, 95, "40.00", status="covered", covered="40.00"),  # o adiantamento pagou inteira
        item(6, 99, "30.00", status="paid"),  # paga por fora: não vira dívida
        item(7, 99, "30.00", status="removed"),
    ]
    done = sync(db_session, connect, incremental=False)
    assert (done.read, done.created, done.updated, done.waiting) == (7, 2, 0, 0)
    found = payables(db_session)
    assert sorted(found) == [FIRST, SECOND]
    first = found[FIRST]
    assert (first.type, first.amount, first.payeeName, first.importKey) == (
        "real",
        Decimal("210.00"),
        "2 entrevistadores",
        "connect:12:2027-01-01",
    )
    assert first.description == "Entrevistadores do Connect · 12 Pesquisa de satisfação"
    assert (first.company_id, first.unit_id, first.cost_center_id) == (
        world["company"].id,
        world["unit"].id,
        world["center"].id,
    )
    assert (first.category_id, first.payment_method_id) == (
        world["category"].id,
        world["method"].id,
    )
    assert (first.issueDate is not None, first.competence, first.canceledAt) == (
        True,
        "2026-12",
        None,
    )
    assert [(a.project_id, a.amount) for a in first.allocations] == [
        (world["project"].id, Decimal("210.00"))
    ]
    assert people(first) == {
        87: ("Ana Exemplo", "60.00", "NF", "Recebida"),
        91: ("Bruno Exemplo", "150.00", "NF", "Pendente"),
    }
    assert people(found[SECOND]) == {87: ("Ana Exemplo", "40.00", "NF", "Recebida")}
    assert found[SECOND].payeeName == "1 entrevistador"
    # o espelho dos comprovantes também ficou com os itens
    assert db_session.query(ConnectPayableItem).count() == 7


def test_running_again_changes_nothing_and_a_new_launch_joins_its_payable(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00"), item(3, 91, "150.00", minutes=2)]
    sync(db_session, connect, incremental=False)
    again = sync(db_session, connect)
    assert (again.read, again.created, again.updated) == (0, 0, 0)
    # a leitura seguinte pede desde o último item visto, menos a margem
    assert connect.payables_since[-1] == (
        12,
        NOW + timedelta(minutes=2) - connect_sync.SINCE_MARGIN,
    )
    connect.payables += [item(8, 91, "50.00", minutes=10), item(9, 100, "70.00", minutes=10)]
    later = sync(db_session, connect)
    assert (later.read, later.created, later.updated) == (2, 0, 1)
    first = payables(db_session)[FIRST]
    assert (first.amount, first.payeeName) == (Decimal("310.00"), "3 entrevistadores")
    assert [a.amount for a in first.allocations] == [Decimal("310.00")]
    assert people(first) == {
        87: ("Ana Exemplo", "40.00", "NF", "Recebida"),
        91: ("Bruno Exemplo", "200.00", "NF", "Pendente"),
        100: ("Carla Exemplo", "70.00", "RPA", None),
    }
    assert db_session.query(Payable).count() == 1


def test_returned_interviews_leave_and_an_empty_payable_is_canceled(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00"), item(3, 91, "150.00"), item(4, 87, "40.00", SECOND)]
    sync(db_session, connect, incremental=False)
    connect.payables = [
        item(1, 87, "40.00"),
        item(3, 91, "150.00", status="returned", minutes=5),
        item(4, 87, "40.00", SECOND, status="removed", minutes=5),
    ]
    done = sync(db_session, connect)
    assert done.updated == 2
    found = payables(db_session)
    assert (found[FIRST].amount, found[FIRST].canceledAt) == (Decimal("40.00"), None)
    # sem pessoa nova a nota não é relida: a linha fica com o que tinha
    assert people(found[FIRST]) == {87: ("Ana Exemplo", "40.00", "NF", "Recebida")}
    # tudo devolvido: a conta sai das contas sem ser apagada, com o valor que tinha
    assert found[SECOND].canceledAt is not None
    assert found[SECOND].amount == Decimal("40.00")
    # e volta se o Connect lançar de novo para a mesma data
    connect.payables.append(item(10, 87, "40.00", SECOND, minutes=9))
    sync(db_session, connect)
    assert payables(db_session)[SECOND].canceledAt is None


def test_a_project_without_unit_or_cost_center_waits_for_the_register(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    project = world["project"]
    project.unit_id = None
    db_session.commit()
    connect.payables = [item(1, 87, "40.00")]
    done = sync(db_session, connect, incremental=False)
    assert (done.created, done.waiting) == (0, 1)
    assert payables(db_session) == {}
    # o que espera nem é lido no Connect (04/12: todo projeto de lá entra em Cadastros)
    assert (connect.payables_since, connect.advances_read) == ([], [])
    assert db_session.query(ConnectPayableItem).count() == 0
    # o financeiro completou o cadastro: a próxima rodada, mesmo a curta e sem os adiantamentos de
    # todo projeto, lê o projeto inteiro e cria a conta
    project.unit_id = world["unit"].id
    db_session.commit()
    later = sync(db_session, connect, advances=False)
    assert (later.read, later.created, later.waiting) == (1, 1, 0)
    assert (connect.payables_since, connect.advances_read) == ([(12, None)], [12])
    assert people(payables(db_session)[FIRST]) == {87: ("Ana Exemplo", "40.00", "NF", "Recebida")}


def test_only_the_ready_projects_are_read_however_many_came_from_the_connect(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    """Desde 04/12 todo projeto do Connect entra em Cadastros (uns 1.400 em produção), quase todos
    sem unidade ou encerrados. A folha e a conferência leem só os prontos: ler todos a cada rodada
    passaria do limite de chamadas do Connect (S1 da revisão de 04/12)."""
    for pid in range(100, 150):
        db_session.add_all(
            [
                Project(code=str(pid), title=f"Projeto {pid}", connect_project_id=pid),
                ProjectRef(connect_project_id=pid, title=f"Projeto {pid}"),
            ]
        )
    closed = Project(
        code="150",
        title="Encerrado",
        connect_project_id=150,
        unit_id=world["unit"].id,
        cost_center_id=world["center"].id,
        status="encerrado",
    )
    db_session.add_all([closed, ProjectRef(connect_project_id=150, title="Encerrado")])
    db_session.commit()
    connect.payables = [item(1, 87, "40.00")]
    done = sync(db_session, connect, incremental=False)
    assert (done.created, done.waiting) == (1, 51)
    assert [pid for pid, _ in connect.payables_since] == [12]
    assert connect.advances_read == [12]


def test_a_payable_with_a_payment_is_not_recalculated(
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    sync(db_session, connect, incremental=False)
    payable = payables(db_session)[FIRST]
    account = BankAccount(company_id=world["company"].id, name="Itaú")
    db_session.add(account)
    db_session.flush()
    db_session.add(
        PayablePayment(
            payable_id=payable.id,
            paidOn=date(2026, 12, 30),
            amount=Decimal("40.00"),
            bank_account_id=account.id,
            payment_method_id=world["method"].id,
            created_by_user_id=make_user().id,
        )
    )
    db_session.commit()
    connect.payables.append(item(2, 91, "150.00", minutes=5))
    done = sync(db_session, connect)
    assert (done.updated, done.frozen) == (0, 1)
    assert payables(db_session)[FIRST].amount == Decimal("40.00")


def test_connect_down_writes_nothing(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    connect.down = True
    with pytest.raises(ConnectUnavailable):
        sync(db_session, connect)
    assert db_session.query(ConnectPayableItem).count() == 0
    assert payables(db_session) == {}


def test_without_the_account_plan_the_payroll_stops_and_says_why(
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    caplog: pytest.LogCaptureFixture,
) -> None:
    world["category"].active = False
    db_session.commit()
    connect.payables = [item(1, 87, "40.00")]
    caplog.set_level(logging.WARNING)
    assert sync(db_session, connect, incremental=False).created == 0
    assert "Folha do Connect parada: plano de contas 006.047" in caplog.text
    assert "Ana" not in caplog.text  # nome de pessoa nunca no log
    world["category"].active = True
    db_session.commit()
    assert sync(db_session, connect).created == 1


def test_the_periodic_search_brings_the_payroll_after_the_projects(
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(dispatcher, "_last_full_read", None)
    monkeypatch.setattr(dispatcher, "CONNECT_PAYROLL_FROM", START)
    connect.payables = [item(1, 87, "40.00")]
    caplog.set_level(logging.INFO)
    # desligada por padrão (CONNECT_PAYROLL_ENABLED): a busca traz os projetos e não a folha
    assert dispatcher.sync_projects_once(connect, lambda: db_session, now=NOW) is not None
    assert payables(db_session) == {}
    assert connect.payables_since == []
    later = NOW + timedelta(minutes=1)
    assert dispatcher.sync_projects_once(connect, lambda: db_session, now=later, payroll=True)
    assert "Folha do Connect: 1 contas novas" in caplog.text
    assert "Ana" not in caplog.text
    assert list(payables(db_session)) == [FIRST]


def test_only_launches_from_the_start_date_enter_and_without_it_nothing_runs(
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # o Connect manda só o dia (launchedOn); o cliente grava meia-noite UTC (connect_http)
    connect.payables = [
        item(1, 87, "40.00"),
        # lançada antes do corte: o sistema antigo já pagou, mesmo "a pagar" no Connect
        item(2, 91, "150.00", launched=datetime(2026, 11, 30, tzinfo=UTC)),
        # lançada no próprio dia do corte: entra
        item(3, 100, "70.00", launched=datetime(2026, 12, 1, tzinfo=UTC)),
    ]
    caplog.set_level(logging.WARNING)
    off = connect_payroll.sync_payroll(db_session, connect, incremental=False)
    assert (off.created, connect.payables_since) == (0, [])
    assert "Folha do Connect parada: falta CONNECT_PAYROLL_FROM" in caplog.text
    sync(db_session, connect, incremental=False)
    first = payables(db_session)[FIRST]
    assert set(people(first)) == {87, 100}
    assert first.amount == Decimal("110.00")
    # e a competência é a do dia lançado (01/12), não a do dia anterior
    assert first.competence == "2026-12"
    # o espelho dos comprovantes fica com tudo
    assert db_session.query(ConnectPayableItem).count() == 3


def test_a_closed_project_waits_and_its_payable_does_not_change(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    sync(db_session, connect, incremental=False)
    world["project"].status = "encerrado"
    db_session.commit()
    connect.payables.append(item(2, 91, "150.00", minutes=5))
    done = sync(db_session, connect)
    assert (done.read, done.updated, done.waiting) == (0, 0, 1)
    assert payables(db_session)[FIRST].amount == Decimal("40.00")


def test_the_payable_follows_the_mirror_and_the_project_register(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    sync(db_session, connect, incremental=False)
    # a conciliação releu uma pessoa e gravou no espelho (connect_sync.sync_items), sem a busca
    apply_ref = db_session.get(ProjectRef, world["ref"].id)
    assert apply_ref is not None
    connect_sync.apply_item(db_session, apply_ref, item(1, 87, "55.00", minutes=3))
    other_unit = BusinessUnit(company_id=world["company"].id, name="Saúde")
    other_center = CostCenter(name="Saúde")
    db_session.add_all([other_unit, other_center])
    db_session.flush()
    world["project"].unit_id = other_unit.id
    world["project"].cost_center_id = other_center.id
    world["project"].title = "Pesquisa de saúde"
    db_session.commit()
    done = sync(db_session, connect)
    assert (done.read, done.updated) == (0, 1)
    first = payables(db_session)[FIRST]
    assert (first.amount, first.unit_id, first.cost_center_id) == (
        Decimal("55.00"),
        other_unit.id,
        other_center.id,
    )
    assert first.description == "Entrevistadores do Connect · 12 Pesquisa de saúde"


def test_the_history_shows_what_the_connect_did(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00"), item(3, 91, "150.00")]
    sync(db_session, connect, incremental=False)
    connect.payables[1] = item(3, 91, "150.00", status="returned", minutes=5)
    sync(db_session, connect)
    payable = payables(db_session)[FIRST]
    shown = payable_service.detail(db_session, payable.id)
    assert shown["createdBy"] == "P+ Connect"
    # o mais novo primeiro, como na tela
    assert [(e["userName"], e["text"]) for e in shown["events"]] == [
        ("P+ Connect", "Mudou no P+ Connect: R$ 190,00 → R$ 40,00"),
        ("P+ Connect", "Lançada pelo P+ Connect: 2 entrevistadores, R$ 190,00"),
    ]
    assert shown["updatedBy"] == "P+ Connect"


def test_a_closed_month_only_blocks_new_payables_like_the_manual_launch(
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    make_user: Callable[..., User],
) -> None:
    user = make_user()
    company = world["company"].id
    # o mês do vencimento fechado não impede: a conta é lançada hoje
    db_session.add(PeriodClosing(company_id=company, month="2027-01", closed_by_id=user.id))
    db_session.commit()
    connect.payables = [item(1, 87, "40.00")]
    assert sync(db_session, connect, incremental=False).created == 1
    # o mês de hoje fechado: conta nova não entra; a que existe segue o Connect, como a edição
    # à mão, que também não olha o mês fechado (Q77)
    month = payable_service.today().strftime("%Y-%m")
    db_session.add(PeriodClosing(company_id=company, month=month, closed_by_id=user.id))
    db_session.commit()
    connect.payables += [item(2, 87, "40.00", minutes=5), item(3, 91, "10.00", SECOND, minutes=5)]
    done = sync(db_session, connect)
    assert (done.created, done.updated, done.frozen) == (0, 1, 1)
    assert sorted(payables(db_session)) == [FIRST]
    assert payables(db_session)[FIRST].amount == Decimal("80.00")


def test_someone_already_in_another_payable_gets_name_and_invoice_in_the_new_one(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    sync(db_session, connect, incremental=False)
    # a Ana ganha entrevista em outra data: a conta nova já nasce com o nome e a nota dela
    connect.payables.append(item(2, 87, "40.00", SECOND, minutes=5))
    assert sync(db_session, connect).created == 1
    assert people(payables(db_session)[SECOND]) == {87: ("Ana Exemplo", "40.00", "NF", "Recebida")}


def advance(number: int, person: int, amount: str, due: date = FIRST, **kw: Any) -> ConnectAdvance:
    return ConnectAdvance(
        advance_id=number,
        interviewer_id=person,
        project_id=12,
        amount=Decimal(amount),
        launched_at=kw.get("launched", datetime(2026, 12, 1, tzinfo=UTC)),
        due_on=due,
        status=kw.get("status", "to_pay"),
        paid_on=None,
        updated_at=NOW + timedelta(minutes=kw.get("minutes", 0)),
    )


def test_an_older_advances_list_does_not_retire_what_a_newer_read_stored(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    """Duas leituras ao mesmo tempo (a rodada da folha e um aviso): a lista de `/advances` lida
    antes de o adiantamento existir não o dá como apagado depois que a leitura mais nova o gravou
    (C2 da revisão de 04/12)."""
    newer = advance(7, 87, "30.00")
    read = connect.list_advances

    def racing(connect_project_id: int) -> list[ConnectAdvance]:
        listed = read(connect_project_id)  # a lista de antes do adiantamento
        connect_sync.apply_advance(db_session, world["ref"], newer)  # o aviso grava o novo
        db_session.commit()
        return listed

    connect.list_advances = racing  # type: ignore[method-assign]
    sync(db_session, connect, incremental=False)
    db_session.expire_all()
    row = db_session.query(ConnectPayableItem).filter_by(connect_advance_id=7).one()
    assert row.status == "a_pagar"
    # e o apagado de verdade (gravado antes da leitura e fora da lista) continua saindo
    connect.list_advances = read  # type: ignore[method-assign]
    sync(db_session, connect, incremental=False)
    db_session.expire_all()
    assert db_session.query(ConnectPayableItem).filter_by(connect_advance_id=7).one().status == (
        "cancelado"
    )


def test_the_advance_to_pay_is_its_own_line_of_the_person(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    # decisão do Bruno de 03/12: o adiantamento entra na conta do vencimento dele, em linha à parte
    connect.payables = [item(1, 87, "40.00"), item(2, 91, "150.00")]
    connect.advances = [
        advance(31, 87, "105.00"),
        advance(32, 91, "50.00", status="paid"),  # já pago: fica fora
        advance(33, 100, "70.00", launched=datetime(2026, 11, 30, tzinfo=UTC)),  # antes do corte
        advance(34, 100, "20.00", due=SECOND),
    ]
    done = sync(db_session, connect, incremental=False)
    assert done.created == 2
    found = payables(db_session)
    first = found[FIRST]
    lines = sorted(
        (i.connect_interviewer_id, i.documentType, i.name, str(i.amount), i.invoiceStatus)
        for i in first.items
    )
    assert lines == [
        (87, "Adiantamento", "Ana Exemplo", "105.00", None),
        (87, "NF", "Ana Exemplo", "40.00", "Recebida"),
        (91, "NF", "Bruno Exemplo", "150.00", "Pendente"),
    ]
    # duas pessoas, mesmo com três linhas; o total soma o adiantamento
    assert (first.payeeName, first.amount) == ("2 entrevistadores", Decimal("295.00"))
    assert [(i.documentType, str(i.amount)) for i in found[SECOND].items] == [
        ("Adiantamento", "20.00")
    ]
    # o adiantamento pago numa rodada seguinte sai da conta; a entrevista da pessoa fica
    connect.advances[0] = advance(31, 87, "105.00", status="paid", minutes=5)
    assert sync(db_session, connect).updated == 1
    first = payables(db_session)[FIRST]
    assert sorted((i.connect_interviewer_id, i.documentType) for i in first.items) == [
        (87, "NF"),
        (91, "NF"),
    ]
    assert first.amount == Decimal("190.00")


def test_an_advance_removed_in_the_connect_leaves_the_payable(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    connect.advances = [advance(31, 87, "105.00")]
    sync(db_session, connect, incremental=False)
    assert payables(db_session)[FIRST].amount == Decimal("145.00")
    connect.advances = []  # apagado no Connect: some da lista, que vem inteira
    assert sync(db_session, connect).updated == 1
    first = payables(db_session)[FIRST]
    assert ([i.documentType for i in first.items], first.amount) == (["NF"], Decimal("40.00"))


def test_the_advance_waits_while_the_person_has_an_open_interview_before_the_cutoff(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    # Q79: o Connect usa o adiantamento na entrevista mais antiga sem baixa, e não sabe do que o
    # sistema antigo pagou; o adiantamento da pessoa espera para não sair duas vezes
    november = datetime(2026, 11, 20, tzinfo=UTC)
    connect.payables = [
        item(1, 87, "40.00"),
        item(2, 87, "30.00", status="covered", covered="30.00", launched=november),
        item(3, 91, "150.00"),
    ]
    connect.advances = [advance(31, 87, "105.00"), advance(32, 91, "50.00")]
    done = sync(db_session, connect, incremental=False)
    first = payables(db_session)[FIRST]
    assert sorted((i.connect_interviewer_id, i.documentType) for i in first.items) == [
        (87, "NF"),
        (91, "Adiantamento"),
        (91, "NF"),
    ]
    assert (done.held, first.amount) == (1, Decimal("240.00"))
    # a equipe marca no Connect a entrevista antiga como paga: o adiantamento entra
    connect.payables[1] = item(2, 87, "30.00", status="paid", launched=november, minutes=5)
    assert sync(db_session, connect).updated == 1
    first = payables(db_session)[FIRST]
    assert (87, "Adiantamento") in {(i.connect_interviewer_id, i.documentType) for i in first.items}
    assert first.amount == Decimal("345.00")
