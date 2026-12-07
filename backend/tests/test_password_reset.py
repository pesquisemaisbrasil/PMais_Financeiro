"""Recuperar a senha esquecida (06/12/2026, decisão do Bruno): na tela de login, "Esqueci minha
senha" avisa os administradores; em Acessos, o admin gera uma senha provisória, mostrada uma vez,
que a pessoa troca no próximo login. O autenticador continua."""

import itertools
from collections.abc import Callable

import pyotp
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from core.security import verify_password
from models.login_event import LoginEvent
from models.notification import Notification
from models.user import User
from schemas.user import validate_password_strength
from services import people
from services.auth import create_access_token
from tests.conftest import PASSWORD, TOTP_SECRET

FORGOT = "/auth/password/forgot"
_emails = itertools.count(1)


def person(make_user: Callable[..., User], role: str = "financeiro") -> User:
    return make_user(email=f"pessoa{next(_emails)}@pesquisemais.com.br", role=role)


def auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def reset(client: TestClient, editor: User, target: User, code: str | None = None) -> object:
    return client.post(
        f"/admin/pessoas/{target.id}/senha",
        json={"code": pyotp.TOTP(TOTP_SECRET).now() if code is None else code},
        headers=auth(editor),
    )


def test_forgetting_the_password_warns_who_can_reset_it_and_says_nothing_else(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    admin = person(make_user, "admin")
    boss = person(make_user, "superadmin")
    ana = person(make_user)
    # o e-mail que não existe recebe a mesma resposta, sem aviso a ninguém
    assert client.post(FORGOT, json={"email": "ninguem@x.com"}).status_code == 204
    assert db_session.query(Notification).count() == 0

    assert client.post(FORGOT, json={"email": ana.email.upper()}).status_code == 204
    notices = db_session.query(Notification).filter_by(type="password_reset_request").all()
    assert sorted(n.user_id for n in notices) == sorted([admin.id, boss.id])
    assert {(n.title, n.link) for n in notices} == {
        (f"{ana.name} pediu uma senha nova", "/acessos")
    }
    # o pedido repetido na mesma hora não enche os avisos, e não conta como erro de login
    assert client.post(FORGOT, json={"email": ana.email}).status_code == 204
    assert db_session.query(Notification).count() == 2
    event = db_session.query(LoginEvent).filter_by(user_id=ana.id).one()
    assert (event.reason, event.emailHash) == ("password_reset_requested", None)

    # a senha de um admin, só o super admin redefine: só ele é avisado
    before = db_session.query(Notification).count()
    other = person(make_user, "admin")
    client.post(FORGOT, json={"email": other.email})
    new = db_session.query(Notification).order_by(Notification.id).all()[before:]
    assert [n.user_id for n in new] == [boss.id]


def test_the_admin_gets_a_temporary_password_once_and_the_person_changes_it(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    admin = person(make_user, "admin")
    ana = person(make_user)
    answer = reset(client, admin, ana)
    assert answer.status_code == 200, answer.text  # type: ignore[attr-defined]
    temporary = answer.json()["temporaryPassword"]  # type: ignore[attr-defined]
    assert validate_password_strength(temporary) == temporary
    db_session.expire_all()
    saved = db_session.get(User, ana.id)
    assert saved is not None and saved.mustChangePassword
    assert verify_password(temporary, saved.passwordHash)
    assert not verify_password(PASSWORD, saved.passwordHash)  # a esquecida deixa de valer
    assert saved.mfaEnabledAt is not None  # o autenticador continua
    event = db_session.query(LoginEvent).filter_by(user_id=ana.id).one()
    assert event.reason == "password_reset"
    # o próximo login pede a senha nova antes do código
    login = client.post("/auth/token", data={"username": ana.email, "password": temporary})
    assert login.status_code == 200 and login.json()["password_change_required"] is True


def test_who_cannot_reset_a_password(client: TestClient, make_user: Callable[..., User]) -> None:
    admin = person(make_user, "admin")
    boss = person(make_user, "superadmin")
    other_admin = person(make_user, "admin")
    ana = person(make_user)
    refusals = [
        (reset(client, admin, admin), 409, people.OWN_PASSWORD),
        (reset(client, person(make_user, "admin"), other_admin), 409, people.NOT_YOUR_PASSWORD),
        (reset(client, person(make_user, "superadmin"), boss), 409, people.NOT_YOUR_PASSWORD),
        (
            reset(client, person(make_user, "admin"), ana, code="000000"),
            422,
            "Código de verificação inválido",
        ),
    ]
    for answer, status_code, detail in refusals:
        assert (answer.status_code, answer.json()["detail"]) == (status_code, detail)  # type: ignore[attr-defined]
    # quem é do financeiro não redefine a senha de ninguém
    assert reset(client, person(make_user), ana).status_code == 403  # type: ignore[attr-defined]
    missing = client.post(
        "/admin/pessoas/999999/senha",
        json={"code": pyotp.TOTP(TOTP_SECRET).now()},
        headers=auth(person(make_user, "admin")),
    )
    assert (missing.status_code, missing.json()["detail"]) == (404, "Pessoa não encontrada")
    # o super admin redefine a de um admin
    assert reset(client, person(make_user, "superadmin"), other_admin).status_code == 200  # type: ignore[attr-defined]
