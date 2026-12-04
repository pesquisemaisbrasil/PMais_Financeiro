# ruff: noqa: F811  (as fixtures importadas são reusadas pelo nome)
"""A conferência diária do espelho com o P+ Connect (fase 2 da integração): a diferença vira linha
em Divergências e nada é corrigido sozinho. O Connect é sempre simulado."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from core import dispatcher
from models.connect_payable_item import ConnectPayableItem
from models.connect_reconciliation import ConnectReconciliationDiff
from models.project_ref import ProjectRef
from models.reference import Project
from services import connect_payroll, connect_reconcile
from services.connect_gateway import ConnectUnavailable
from tests.fakes import FakeConnect
from tests.test_confirmation import auth  # noqa: F401 (fixture)
from tests.test_connect_payroll import NOW, START, advance, connect, item, world  # noqa: F401

DAY = date(2026, 12, 3)


def mirror(db: Session, connect: FakeConnect) -> None:
    """O espelho do projeto inteiro, como a leitura completa da folha deixa."""
    connect_payroll.sync_payroll(db, connect, launched_from=START, incremental=False)


def paid_here(db: Session, interview: int) -> None:
    """Forja a diferença: pago no espelho, ainda a pagar no Connect."""
    row = db.query(ConnectPayableItem).filter_by(connect_interview_id=interview).one()
    row.status, row.paidOn = "pago", DAY
    db.commit()


def diffs(db: Session) -> list[ConnectReconciliationDiff]:
    db.expire_all()
    return db.query(ConnectReconciliationDiff).order_by(ConnectReconciliationDiff.id).all()


def test_a_forged_difference_appears_in_divergences_and_nothing_is_corrected(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    auth: dict[str, str],
) -> None:
    connect.payables = [item(1, 87, "40.00"), item(2, 87, "40.00")]
    mirror(db_session, connect)
    paid_here(db_session, 2)
    assert connect_reconcile.reconcile(db_session, connect, DAY) == 1
    (diff,) = diffs(db_session)
    assert diff.message == (
        "Conferência de 03/12/2026: entrevistas a pagar: aqui 1 (R$ 40,00), no Connect 2 "
        "(R$ 80,00); entrevistas pagas: aqui 1 (R$ 40,00), no Connect 0 (R$ 0,00)."
    )
    # só registra: o espelho continua como estava
    assert db_session.query(ConnectPayableItem).filter_by(status="pago").count() == 1

    (row,) = client.get("/finance/divergences", headers=auth).json()
    assert row == {
        "kind": "conferencia",
        "paymentRef": f"conferencia-{diff.id}",
        "projectId": world["ref"].id,
        "projectTitle": "Pesquisa de satisfação",
        "batchId": None,
        "receiptId": None,
        "page": None,
        "keyMasked": None,
        "amount": None,
        "paidOn": None,
        "code": "conferencia_diaria",
        "message": diff.message,
        "resolvedAt": None,
        "resolvedBy": None,
        "resolutionNote": None,
    }
    by_project = client.get(f"/projects/{world['ref'].id}/finance/divergences", headers=auth)
    assert [r["kind"] for r in by_project.json()] == ["conferencia"]

    # no dia seguinte, a mesma diferença atualiza a mesma linha
    assert connect_reconcile.reconcile(db_session, connect, DAY + timedelta(days=1)) == 1
    (diff,) = diffs(db_session)
    assert (diff.firstSeenOn, diff.lastSeenOn) == (DAY, DAY + timedelta(days=1))
    assert diff.message.startswith("Conferência de 04/12/2026: ")
    assert diff.message.endswith("Diferença vista desde 03/12/2026.")

    url = f"/finance/divergences/{row['paymentRef']}/resolve"
    note = "O Pix saiu e o time do Connect vai marcar como pago lá"
    assert client.post(url, json={"note": note}, headers=auth).status_code == 204
    (row,) = client.get("/finance/divergences", headers=auth).json()
    assert row["resolvedAt"] and row["resolvedBy"] == "Ana" and row["resolutionNote"] == note
    again = client.post(url, json={"note": "de novo"}, headers=auth)
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Essa divergência já foi marcada como resolvida",
    )
    for unknown in ("conferencia-999", "conferencia-abc", "conferencia-²"):
        url = f"/finance/divergences/{unknown}/resolve"
        missing = client.post(url, json={"note": "x"}, headers=auth)
        assert (missing.status_code, missing.json()["detail"]) == (
            404,
            "Divergência não encontrada",
        )

    # resolvida e ainda diferente no dia seguinte: linha nova
    assert connect_reconcile.reconcile(db_session, connect, DAY + timedelta(days=2)) == 1
    assert [d.resolvedAt is None for d in diffs(db_session)] == [False, True]


def test_the_note_of_a_conference_divergence_refuses_cpf_and_pix_key(
    client: TestClient,
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    auth: dict[str, str],
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    mirror(db_session, connect)
    paid_here(db_session, 1)
    connect_reconcile.reconcile(db_session, connect, DAY)
    (diff,) = diffs(db_session)
    refused = client.post(
        f"/finance/divergences/conferencia-{diff.id}/resolve",
        json={"note": "Paguei de novo na chave 529.982.247-25"},
        headers=auth,
    )
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "Não escreva CPF nem chave Pix no que foi feito: eles não são guardados",
    )
    assert diffs(db_session)[0].resolvedAt is None


def test_no_difference_writes_nothing(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [
        item(1, 87, "40.00"),
        item(2, 87, "40.00", covered="40.00", status="covered"),
        item(3, 91, "30.00", status="paid"),
        item(4, 91, "30.00", status="removed"),
    ]
    connect.advances = [advance(31, 87, "100.00"), advance(32, 91, "50.00")]
    mirror(db_session, connect)
    # o adiantamento apagado no Connect some de /advances e fica "cancelado" aqui: não é diferença
    connect.advances = [advance(31, 87, "100.00")]
    mirror(db_session, connect)
    assert connect_reconcile.reconcile(db_session, connect, DAY) == 0
    assert diffs(db_session) == []


def test_what_changed_in_the_last_minutes_waits_for_the_next_conference(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    mirror(db_session, connect)
    # lançada agora: o aviso pode ainda não ter chegado ao espelho
    connect.payables.append(replace(item(2, 87, "40.00"), updated_at=datetime.now(UTC)))
    assert connect_reconcile.reconcile(db_session, connect, DAY) == 0
    # passados os 10 minutos, a falta no espelho aparece
    connect.payables[1] = item(2, 87, "40.00")
    assert connect_reconcile.reconcile(db_session, connect, DAY) == 1
    assert "entrevistas a pagar: aqui 1 (R$ 40,00), no Connect 2" in diffs(db_session)[0].message


def test_only_linked_projects_with_recent_movement_are_checked(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    # sem item a pagar nem baixa nos últimos 30 dias: fora
    old = item(1, 87, "40.00", status="paid")
    connect.payables = [replace(old, paid_on=DAY - timedelta(days=31))]
    mirror(db_session, connect)
    # projeto do espelho sem ligação com Cadastros, e projeto ligado esperando unidade (a folha não
    # o lê, S1 de 04/12): nos dois, o espelho só tem quem passou nos comprovantes
    loose = ProjectRef(connect_project_id=99, title="Sem cadastro", paymentTermDays=30)
    waiting = ProjectRef(connect_project_id=98, title="Esperando unidade", paymentTermDays=30)
    db_session.add_all(
        [loose, waiting, Project(code="98", title="Esperando", connect_project_id=98)]
    )
    db_session.flush()
    for interview, ref in ((500, loose), (501, waiting)):
        db_session.add(
            ConnectPayableItem(
                kind="entrevista",
                connect_interview_id=interview,
                project_ref_id=ref.id,
                connect_interviewer_id=87,
                amount=40,
                launchedAt=NOW,
                dueOn=DAY,
                status="a_pagar",
                connectUpdatedAt=NOW,
            )
        )
    db_session.commit()
    connect.payables_since = []
    assert connect_reconcile.reconcile(db_session, connect, DAY) == 0
    assert connect.payables_since == []
    # com uma baixa recente, o projeto ligado volta a ser conferido
    connect.payables = [
        replace(old, paid_on=DAY - timedelta(days=3), updated_at=NOW + timedelta(minutes=1))
    ]
    mirror(db_session, connect)
    connect.payables_since = []
    assert connect_reconcile.reconcile(db_session, connect, DAY) == 0
    assert connect.payables_since == [(12, None)]


def test_the_connect_down_records_nothing(
    db_session: Session, world: dict[str, Any], connect: FakeConnect
) -> None:
    connect.payables = [item(1, 87, "40.00")]
    mirror(db_session, connect)
    paid_here(db_session, 1)
    connect.down = True
    with pytest.raises(ConnectUnavailable):
        connect_reconcile.reconcile(db_session, connect, DAY)
    assert diffs(db_session) == []


def test_the_daily_full_read_ends_with_the_conference(
    db_session: Session,
    world: dict[str, Any],
    connect: FakeConnect,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dispatcher, "CONNECT_PAYROLL_FROM", START)
    connect.payables = [item(1, 87, "40.00")]
    mirror(db_session, connect)
    paid_here(db_session, 1)
    # a rodada periódica não confere
    monkeypatch.setattr(dispatcher, "_last_full_read", NOW)
    later = NOW + timedelta(minutes=1)
    assert dispatcher.sync_projects_once(connect, lambda: db_session, now=later, payroll=True)
    assert diffs(db_session) == []
    # a leitura completa do dia (e a da subida), sim; sem a folha ligada, não
    monkeypatch.setattr(dispatcher, "_last_full_read", None)
    assert dispatcher.sync_projects_once(connect, lambda: db_session, now=later, payroll=False)
    assert diffs(db_session) == []
    # a folha ligada sem a data de corte não roda: o espelho não foi relido, não se confere (C6)
    monkeypatch.setattr(dispatcher, "CONNECT_PAYROLL_FROM", None)
    monkeypatch.setattr(dispatcher, "_last_full_read", None)
    assert dispatcher.sync_projects_once(connect, lambda: db_session, now=later, payroll=True)
    assert diffs(db_session) == []
    monkeypatch.setattr(dispatcher, "CONNECT_PAYROLL_FROM", START)
    monkeypatch.setattr(dispatcher, "_last_full_read", None)
    assert dispatcher.sync_projects_once(connect, lambda: db_session, now=later, payroll=True)
    assert len(diffs(db_session)) == 1
    # o Connect fora do ar na conferência: a leitura completa fica para a próxima rodada
    monkeypatch.setattr(dispatcher, "_last_full_read", None)

    def down(*args: Any, **kwargs: Any) -> int:
        raise ConnectUnavailable

    monkeypatch.setattr(connect_reconcile, "reconcile", down)
    assert (
        dispatcher.sync_projects_once(connect, lambda: db_session, now=later, payroll=True) is None
    )
    assert dispatcher._last_full_read is None
