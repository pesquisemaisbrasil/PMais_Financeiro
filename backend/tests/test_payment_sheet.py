# ruff: noqa: F811  (as fixtures importadas são reusadas pelo nome)
"""Planilha de pagamento da conta Do Connect (fase 3 da integração, spec pagamentos-a-pagar).

Uma linha por pessoa da conta sem baixa, com o valor da conta e a chave Pix completa pedida ao
Connect na hora: a planilha não fica guardada e a chave não vai para o log. Pede o autenticador.
A conta que muda depois da planilha (chave trocada, valor, cancelada) fica com a planilha
desatualizada até outra ser baixada. O Connect é sempre simulado."""

import io
import itertools
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pyotp
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from core import dispatcher
from main import app
from models.notification import Notification
from models.payable import Payable, PayableEvent
from models.reference import Project
from models.user import User
from schemas.connect_contract import EventEnvelope
from services import connect_events
from services.auth import create_access_token
from services.connect_gateway import SheetPerson, get_connect
from tests.conftest import TOTP_SECRET
from tests.fakes import FakeConnect
from tests.test_connect_payroll import FIRST, advance, connect, item, payables, sync, world  # noqa: F401

# a conta Do Connect já aprovada na Conferência do Connect
pytestmark = pytest.mark.usefixtures("everything_approved")

ANA_KEY = "ana.exemplo@exemplo.com"
BRUNO_KEY = "+5511999990000"
TITLE = "PRJ-12 Pesquisa de satisfação"
_emails = itertools.count(1)


def url(payable_id: int) -> str:
    return f"/payables/{payable_id}/payment-sheet"


def person(make_user: Callable[..., User]) -> tuple[User, dict[str, str]]:
    """Uma pessoa do financeiro com autenticador. Cada código vale uma vez por pessoa: cada
    download usa uma pessoa nova."""
    user = make_user(email=f"financeiro{next(_emails)}@x.com")
    return user, {"Authorization": f"Bearer {create_access_token(user.id)}"}


def download(client: TestClient, make_user: Callable[..., User], payable_id: int) -> Any:
    _, auth = person(make_user)
    return client.post(url(payable_id), json={"code": pyotp.TOTP(TOTP_SECRET).now()}, headers=auth)


@pytest.fixture
def account(db_session: Session, world: dict[str, Any], connect: FakeConnect) -> Payable:
    """A conta Do Connect de 01/01: Ana com entrevistas e adiantamento (duas linhas, um Pix),
    Bruno com NF pendente e Carla, que tem saldo negativo no Connect."""
    connect.payables = [
        item(1, 87, "40.00"),
        item(2, 87, "40.00"),
        item(3, 91, "150.00"),
        item(4, 100, "30.00"),
    ]
    connect.advances = [advance(7, 87, "30.00")]
    sync(db_session, connect, incremental=False)
    connect.sheet = {
        87: SheetPerson(87, "Ana Exemplo", Decimal("110.00"), True, "email", ANA_KEY, None),
        # o Connect tem menos a pagar a Bruno no projeto: a linha pede conferência
        91: SheetPerson(91, "Bruno Exemplo", Decimal("100.00"), True, "phone", BRUNO_KEY, None),
        100: SheetPerson(100, "Carla Exemplo", Decimal("0.00"), False, None, None, None),
    }
    app.dependency_overrides[get_connect] = lambda: connect
    return payables(db_session)[FIRST]


def read(content: bytes) -> list[list[Any]]:
    sheet = load_workbook(io.BytesIO(content)).active
    assert sheet is not None
    return [[cell.value for cell in row] for row in sheet.iter_rows()]


def events(db: Session, payable_id: int) -> list[PayableEvent]:
    db.expire_all()
    return db.query(PayableEvent).filter_by(payable_id=payable_id).order_by(PayableEvent.id).all()


def outdated(
    client: TestClient, make_user: Callable[..., User], payable_id: int, query: str = ""
) -> bool:
    _, auth = person(make_user)
    listed = client.get(f"/payables?mode=tudo{query}", headers=auth).json()["items"]
    return bool(next(r for r in listed if r["id"] == payable_id)["sheetOutdated"])


def test_one_row_per_person_with_the_key_asked_now_and_nothing_kept(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    user, auth = person(make_user)
    code = pyotp.TOTP(TOTP_SECRET).now()
    answer = client.post(url(account.id), json={"code": code}, headers=auth)
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-disposition"] == (
        'attachment; filename="pagamento-PRJ-12-2027-01-01.xlsx"'
    )
    assert answer.headers["cache-control"] == "no-store"
    rows = read(answer.content)
    assert rows[0][0].startswith(f"Planilha de pagamento · {TITLE}")
    assert rows[1] == [
        "Nome",
        "Tipo de chave Pix",
        "Chave Pix",
        "Valor a pagar (R$)",
        "Previsão de pagamento",
        "Projeto",
        "Atenção",
    ]
    body = [row[:4] + row[5:] for row in rows[2:]]
    assert body == [
        # Ana: as entrevistas e o adiantamento da conta num Pix só
        ["Ana Exemplo", "E-mail", ANA_KEY, Decimal("110"), TITLE, None],
        [
            "Bruno Exemplo",
            "Celular",
            BRUNO_KEY,
            Decimal("150"),
            TITLE,
            "O Connect tem R$ 100,00 a pagar a esta pessoa no projeto: confira antes de pagar; "
            "NF pendente",
        ],
        # o que não se paga fica sem valor e fora do Total
        [
            "Carla Exemplo",
            None,
            None,
            None,
            TITLE,
            "Saldo negativo no Connect (R$ 30,00 na conta): não pagar",
        ],
        ["Total", None, None, Decimal("260"), None, None],
    ]
    assert rows[2][4].date() == FIRST  # a data de pagamento da conta, como data do Excel
    # a chave pedida só das pessoas da conta, em nome de quem baixou
    assert connect.sheet_calls == [(12, [87, 91, 100], user.id, "Ana")]
    # o histórico da conta diz quem gerou; nada fica guardado nem vai para o log
    last = events(db_session, account.id)[-1]
    assert (last.user_id, last.text) == (
        user.id,
        "Gerou a planilha de pagamento: 3 pessoas, 2 chaves Pix do P+ Connect (a planilha não "
        "fica guardada)",
    )
    saved = db_session.get(Payable, account.id)
    assert saved is not None and saved.attachments == [] and saved.sheetGeneratedAt is not None
    for secret in (ANA_KEY, BRUNO_KEY, "Ana Exemplo", "110,00", "150.00"):
        assert secret not in caplog.text


def test_a_name_with_a_formula_or_a_control_character_stays_plain_text(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    account: Payable,
) -> None:
    for line in account.items:
        if line.connect_interviewer_id == 87:
            line.name = "=1+1"
        if line.connect_interviewer_id == 91:
            line.name = "Bruno\x0bExemplo"  # a quebra manual do Word, vinda do Connect
    project = db_session.query(Project).filter_by(connect_project_id=12).one()
    project.title = '=HYPERLINK("http://x")'
    db_session.commit()
    answer = download(client, make_user, account.id)
    assert answer.status_code == 200, answer.text
    sheet = load_workbook(io.BytesIO(answer.content)).active
    assert sheet is not None
    assert (sheet["A3"].value, sheet["A3"].data_type) == ("=1+1", "s")
    assert sheet["A4"].value == "BrunoExemplo"
    assert sheet["F3"].value == 'PRJ-12 =HYPERLINK("http://x")'
    assert sheet["F3"].data_type == "s"


def test_the_authenticator_code_is_asked_again_and_is_required(
    client: TestClient, make_user: Callable[..., User], connect: FakeConnect, account: Payable
) -> None:
    _, auth = person(make_user)
    for body in ({}, {"code": "000000"}):
        refused = client.post(url(account.id), json=body, headers=auth)
        # 422, não 401: a tela não confunde com sessão vencida nem conta o erro duas vezes
        assert (refused.status_code, refused.json()["detail"]) == (
            422,
            "Código de verificação inválido",
        )
    # quem entrou por Google ou Microsoft sem autenticador não baixa a chave completa
    sso = make_user(email="sso@x.com", mfa=False)
    no_mfa = {"Authorization": f"Bearer {create_access_token(sso.id, via_sso=True)}"}
    blocked = client.post(url(account.id), json={}, headers=no_mfa)
    assert (blocked.status_code, blocked.json()["detail"]) == (
        403,
        "Para baixar a planilha com a chave Pix completa, cadastre o autenticador: ele pede o "
        "código de novo a cada planilha.",
    )
    assert connect.sheet_calls == []
    ok = client.post(url(account.id), json={"code": pyotp.TOTP(TOTP_SECRET).now()}, headers=auth)
    assert ok.status_code == 200, ok.text


def test_before_the_switch_no_key_leaves_the_connect(
    client: TestClient, make_user: Callable[..., User], connect: FakeConnect, account: Payable
) -> None:
    connect.writes_enabled = False
    _, auth = person(make_user)
    answer = client.post(url(account.id), json={}, headers=auth)
    assert (answer.status_code, answer.json()["detail"]) == (
        409,
        "A planilha de pagamento com a chave Pix ainda não está ligada: ela liga no dia da "
        "virada, junto com a baixa pelo P+ Connect.",
    )
    assert connect.sheet_calls == []


def test_the_connect_down_refusing_or_at_the_daily_limit_say_so_and_keep_nothing(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
) -> None:
    connect.sheet_limited = True
    limited = download(client, make_user, account.id)
    assert (limited.status_code, limited.json()["detail"]) == (
        429,
        "Limite diário de consultas de chave Pix atingido — fale com o administrador",
    )
    connect.sheet_limited = False
    connect.sheet_refused = "insufficient_scope"
    refused = download(client, make_user, account.id)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "O P+ Connect recusou o pedido da planilha. Fale com o administrador.",
    )
    connect.down = True
    down = download(client, make_user, account.id)
    assert (down.status_code, down.json()["detail"]) == (
        503,
        "O P+ Connect não respondeu — tente de novo em alguns minutos",
    )
    # sem planilha: nada no histórico, e a conta continua sem planilha baixada
    assert not any("planilha de pagamento" in e.text for e in events(db_session, account.id))
    assert db_session.get(Payable, account.id).sheetGeneratedAt is None  # type: ignore[union-attr]


def test_only_an_open_connect_account_with_someone_to_pay_has_a_sheet(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
) -> None:
    missing = download(client, make_user, 999999)
    assert (missing.status_code, missing.json()["detail"]) == (404, "Lançamento não encontrado")
    account.origin = "manual"
    db_session.commit()
    manual = download(client, make_user, account.id)
    assert (manual.status_code, manual.json()["detail"]) == (
        409,
        "Só a conta Do Connect tem planilha de pagamento",
    )
    account.origin = "connect"
    for field in ("canceledAt", "deletedAt"):
        setattr(account, field, datetime.now(UTC))
        db_session.commit()
        closed = download(client, make_user, account.id)
        assert (closed.status_code, closed.json()["detail"]) == (
            409,
            "Conta cancelada ou excluída não tem planilha de pagamento",
        ), field
        setattr(account, field, None)
    for line in account.items:
        line.paidOn = FIRST
    db_session.commit()
    paid = download(client, make_user, account.id)
    assert (paid.status_code, paid.json()["detail"]) == (
        409,
        "Ninguém a pagar nesta conta: as pessoas dela já têm baixa",
    )
    assert connect.sheet_calls == []


def test_a_restricted_account_does_not_download_the_sheet(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    world: dict[str, Any],
    connect: FakeConnect,
    account: Payable,
) -> None:
    user, auth = person(make_user)
    user.companyAccessText = str(world["company"].id)
    db_session.commit()
    refused = client.post(url(account.id), json={"code": "123456"}, headers=auth)
    assert refused.status_code == 403
    assert "todas as empresas" in refused.json()["detail"]
    assert connect.sheet_calls == []


def pix_changed(seq: int, interviewer: int, when: datetime) -> EventEnvelope:
    return EventEnvelope.model_validate(
        {
            "eventId": f"00000000-0000-4000-8000-{seq:012d}",
            "seq": seq,
            "type": "interviewer.pix_changed",
            "version": 1,
            "occurredAt": when.isoformat(),
            "data": {"interviewerId": interviewer, "changedAt": when.isoformat()},
        }
    )


def round_of(db: Session, connect: FakeConnect, *envelopes: EventEnvelope) -> None:
    connect_events.store(db, list(envelopes), "webhook")
    db.commit()
    dispatcher.events_once(connect, lambda: db, payroll=False)


def test_a_key_changed_after_the_sheet_marks_it_outdated_until_a_new_one(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
) -> None:
    """A chave trocada no Connect depois da planilha baixada deixa a planilha desatualizada: a
    etiqueta, uma linha no histórico e um aviso que abre a conta. A troca antes da planilha, ou
    de quem já tem baixa, não marca. A planilha nova diz quem trocou e tira a marca."""
    payable_id = account.id
    for line in account.items:
        if line.connect_interviewer_id == 100:
            line.paidOn = FIRST  # Carla já tem baixa
    db_session.commit()
    assert download(client, make_user, payable_id).status_code == 200
    generated = db_session.get(Payable, payable_id).sheetGeneratedAt  # type: ignore[union-attr]
    assert generated is not None
    generated = generated if generated.tzinfo else generated.replace(tzinfo=UTC)
    after = generated + timedelta(microseconds=1)  # já no passado quando a planilha sai de novo

    round_of(db_session, connect, pix_changed(1, 100, after))  # quem já tem baixa
    round_of(db_session, connect, pix_changed(2, 87, generated - timedelta(hours=1)))  # antes
    assert not outdated(client, make_user, payable_id)
    assert db_session.query(Notification).filter_by(type="sheet_outdated").count() == 0

    round_of(db_session, connect, pix_changed(3, 91, after))
    assert outdated(client, make_user, payable_id)
    changed = [e.text for e in events(db_session, payable_id) if "chave Pix desta" in e.text]
    assert len(changed) == 1 and "Bruno" not in changed[0]
    notices = db_session.query(Notification).filter_by(type="sheet_outdated").all()
    assert {(n.title, n.link) for n in notices} == {
        (
            "Planilha desatualizada: PRJ-12 · pagamento em 01/01/2027",
            f"/contas-a-pagar?conta={payable_id}",
        )
    }
    # o mesmo aviso de novo (pelo feed) não marca outra vez
    round_of(db_session, connect, pix_changed(4, 91, after))
    assert len([e for e in events(db_session, payable_id) if "chave Pix desta" in e.text]) == 1

    # a planilha nova aponta quem trocou a chave e tira a marca
    connect.sheet[91] = SheetPerson(
        91, "Bruno", Decimal("150.00"), True, "phone", "+5511888880000", after
    )
    again = download(client, make_user, payable_id)
    bruno = next(row for row in read(again.content) if row[0] == "Bruno Exemplo")
    assert "Chave Pix trocada em" in bruno[6] and "depois da planilha anterior" in bruno[6]
    assert not outdated(client, make_user, payable_id)


def test_a_key_changed_while_the_sheet_is_generated_keeps_the_mark(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
) -> None:
    """A troca de chave que chega enquanto o Connect entrega as chaves: a planilha pode ter a
    chave velha, então a conta fica marcada (revisão de 04/12)."""
    payable_id = account.id
    keys = connect.payment_sheet_keys

    def changing(
        connect_project_id: int,
        interviewer_ids: list[int],
        finance_user_id: int,
        finance_user_name: str,
    ) -> list[SheetPerson]:
        # a rodada dos avisos corre no meio da geração
        round_of(db_session, connect, pix_changed(9, 91, datetime.now(UTC)))
        return keys(connect_project_id, interviewer_ids, finance_user_id, finance_user_name)

    connect.payment_sheet_keys = changing  # type: ignore[method-assign]
    assert download(client, make_user, payable_id).status_code == 200
    assert outdated(client, make_user, payable_id)


def test_the_account_changing_after_the_sheet_marks_it_outdated(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    connect: FakeConnect,
    account: Payable,
) -> None:
    """Regra 8: o Connect tira uma entrevista depois da planilha baixada; a conta muda de valor e
    a planilha fica desatualizada. Cancelada (ou paga), a conta perde a marca: não há outra
    planilha a baixar."""
    payable_id = account.id
    assert download(client, make_user, payable_id).status_code == 200
    connect.payables[0] = item(1, 87, "40.00", status="removed", minutes=5)
    sync(db_session, connect)
    assert outdated(client, make_user, payable_id)
    texts = [e.text for e in events(db_session, payable_id)]
    assert any(t.startswith("A conta mudou no P+ Connect depois da planilha") for t in texts)
    db_session.get(Payable, payable_id).canceledAt = datetime.now(UTC)  # type: ignore[union-attr]
    db_session.commit()
    assert not outdated(client, make_user, payable_id, "&indicator=cancelados")
