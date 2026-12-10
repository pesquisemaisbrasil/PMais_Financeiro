"""Remover pessoa em Acessos (10/12/2026, pedido do Bruno: "quero ter a opção de remover usuário
também"). Só o super admin, com o código do autenticador. A conta fica desativada, sem apagar: a
pessoa sai no próximo clique, as sessões dela caem e o nome continua no histórico. Volta pelo
servidor (make reativar-conta)."""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyotp
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.reauth import NEEDS_AUTHENTICATOR
from models.login_event import LoginEvent
from models.reference import RecordEvent
from models.refresh_token import RefreshToken
from models.trusted_browser import TrustedBrowser
from models.user import User
from services import people
from services.browsers import PENDING, REFUSED
from tests.conftest import PASSWORD, TOTP_SECRET
from tests.test_add_people import PEOPLE, auth, new_person, person
from tests.test_auth import bearer, login, sign_in
from tests.test_redefinir_senha import _run


def remove(client: TestClient, editor: User, target: User | int, **body: Any) -> Any:
    target_id = target if isinstance(target, int) else target.id
    payload = {"code": pyotp.TOTP(TOTP_SECRET).now(), **body}
    return client.post(f"{PEOPLE}/{target_id}/remover", json=payload, headers=auth(editor))


def test_the_superadmin_removes_a_person_who_leaves_on_the_next_click(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    ana = make_user()  # o e-mail padrão do login dos testes
    token = sign_in(client).json()["access_token"]
    assert client.get("/auth/me", headers=bearer(token)).status_code == 200
    boss = person(make_user, "superadmin")
    waiting = TrustedBrowser(user_id=ana.id, tokenHash="f" * 64, label="Notebook", status=PENDING)
    db_session.add(waiting)
    db_session.commit()

    answer = remove(client, boss, ana)
    assert answer.status_code == 204, answer.text

    # sai no próximo clique, as sessões abertas caem e a senha não entra mais
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401
    db_session.expire_all()
    assert db_session.get(User, ana.id).status == "inactive"  # type: ignore[union-attr]
    open_sessions = db_session.query(RefreshToken).filter_by(user_id=ana.id, revoked=False)
    assert open_sessions.count() == 0
    assert client.post("/auth/token/refresh").status_code == 401
    # o computador que ela pediu não fica esperando para ser liberado
    db_session.refresh(waiting)
    assert (waiting.status, waiting.decided_by_user_id) == (REFUSED, boss.id)
    refused = login(client)
    assert (refused.status_code, refused.json()["detail"]) == (401, "E-mail ou senha incorretos")

    # some da lista, fica no histórico e no registro de acesso, e o e-mail não serve para outra
    ids = [row["id"] for row in client.get(PEOPLE, headers=auth(boss)).json()["people"]]
    assert ana.id not in ids
    events = db_session.query(RecordEvent).filter_by(kind=people.REMOVED_KIND, record_id=ana.id)
    assert [(event.text, event.user_id) for event in events] == [("Conta de Ana removida", boss.id)]
    reasons = db_session.query(LoginEvent.reason).filter_by(user_id=ana.id).all()
    assert "account_removed" in [reason for (reason,) in reasons]
    taken = new_person(client, person(make_user, "superadmin"), email=ana.email)
    assert (taken.status_code, taken.json()["detail"]) == (409, people.EMAIL_INACTIVE)


def test_who_cannot_remove(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    boss = person(make_user, "superadmin")
    other_boss = person(make_user, "superadmin")
    ana = person(make_user)
    refusals = [
        (remove(client, person(make_user, "admin"), ana), 403, people.ONLY_SUPERADMIN),
        (remove(client, person(make_user), ana), 403, people.ONLY_SUPERADMIN),
        (remove(client, boss, boss), 409, people.OWN_REMOVAL),
        (remove(client, person(make_user, "superadmin"), other_boss), 409, people.NOT_YOUR_REMOVAL),
        (
            remove(client, person(make_user, "superadmin"), ana, code="000000"),
            422,
            "Código de verificação inválido",
        ),
        (
            remove(client, person(make_user, "superadmin", mfa=False), ana, code=None),
            403,
            NEEDS_AUTHENTICATOR,
        ),
        (remove(client, person(make_user, "superadmin"), 999999), 404, "Pessoa não encontrada"),
        (
            remove(client, person(make_user, "superadmin"), person(make_user, status="inactive")),
            404,
            "Pessoa não encontrada",
        ),
    ]
    for answer, status_code, detail in refusals:
        assert (answer.status_code, answer.json()["detail"]) == (status_code, detail)
    db_session.expire_all()
    assert db_session.get(User, ana.id).status == "active"  # type: ignore[union-attr]
    assert db_session.query(RecordEvent).filter_by(kind=people.REMOVED_KIND).count() == 0
    # na lista, o super admin remove quem não é super admin, e não a própria conta
    rows = {row["id"]: row for row in client.get(PEOPLE, headers=auth(boss)).json()["people"]}
    assert (rows[ana.id]["canRemove"], rows[boss.id]["canRemove"]) == (True, False)
    assert rows[other_boss.id]["canRemove"] is False
    admin_rows = client.get(PEOPLE, headers=auth(person(make_user, "admin"))).json()["people"]
    assert not any(row["canRemove"] for row in admin_rows)


def test_the_last_admin_is_not_removed(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    vivi = person(make_user, "admin")
    boss = person(make_user, "superadmin")
    code = pyotp.TOTP(TOTP_SECRET).now()

    def can_remove_vivi() -> bool:
        rows = client.get(PEOPLE, headers=auth(boss)).json()["people"]
        return next(row["canRemove"] for row in rows if row["id"] == vivi.id)

    assert can_remove_vivi() is False  # o botão nem aparece
    answer = remove(client, boss, vivi, code=code)
    assert (answer.status_code, answer.json()["detail"]) == (409, people.LAST_ADMIN)
    db_session.expire_all()
    assert db_session.get(User, vivi.id).status == "active"  # type: ignore[union-attr]
    # com outro admin ativo, pode; e a recusa veio antes do código, que ainda vale
    person(make_user, "admin")
    assert can_remove_vivi() is True
    assert remove(client, boss, vivi, code=code).status_code == 204


def test_the_server_command_reactivates_the_account(tmp_path: Path) -> None:
    """make reativar-conta roda o scripts/reativar_conta.py dentro da API."""
    database = tmp_path / "contas.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{database}", "CREATE_USER_PASSWORD": PASSWORD}
    setup = (
        "from db.connection import Base, engine; import models.user, models.refresh_token, "
        "models.login_event, models.mfa_recovery_code; Base.metadata.create_all(engine)"
    )
    assert _run(env, "-c", setup).returncode == 0
    created = _run(
        env, "scripts/create_user.py", "--email", "ana@pesquisemais.invalid", "--name", "Ana"
    )
    assert created.returncode == 0, created.stderr
    script = "scripts/reativar_conta.py"

    unknown = _run(env, script, "--email", "ninguem@pesquisemais.invalid")
    assert (unknown.returncode, "Nenhuma conta com esse e-mail" in unknown.stderr) == (1, True)
    active = _run(env, script, "--email", "ana@pesquisemais.invalid")
    assert (active.returncode, "Essa conta já está ativa" in active.stderr) == (1, True)

    remove_it = (
        "from db.connection import SessionLocal; from models.user import User; "
        "db = SessionLocal(); db.query(User).one().status = 'inactive'; db.commit()"
    )
    assert _run(env, "-c", remove_it).returncode == 0
    done = _run(env, script, "--email", " Ana@PesquiseMais.invalid ")
    assert done.returncode == 0, done.stderr
    assert "Conta reativada" in done.stdout

    check = (
        "from db.connection import SessionLocal; from models.user import User; "
        "from models.login_event import LoginEvent; db = SessionLocal(); "
        "print(db.query(User).one().status, [e.reason for e in db.query(LoginEvent).all()])"
    )
    state = _run(env, "-c", check)
    assert state.stdout.strip() == "active ['account_reactivated']", state.stderr
