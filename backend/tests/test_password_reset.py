"""Recuperar a senha esquecida (06/12/2026, decisão do Bruno): na tela de login, "Esqueci minha
senha" avisa os administradores; em Acessos, o admin gera uma senha provisória, mostrada uma vez,
que a pessoa troca no próximo login. O autenticador continua."""

import itertools
from collections.abc import Callable
from typing import Any

import pyotp
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.reauth import NEEDS_AUTHENTICATOR
from core.limiter import limiter
from core.security import verify_password
from models.login_event import LoginEvent
from models.notification import Notification
from models.reference import RecordEvent
from models.user import User
from schemas.user import validate_password_strength
from services import people
from services.auth import create_access_token
from tests.conftest import PASSWORD, TOTP_SECRET

FORGOT = "/auth/password/forgot"
_emails = itertools.count(1)


def person(make_user: Callable[..., User], role: str = "financeiro", **extra: Any) -> User:
    return make_user(email=f"pessoa{next(_emails)}@pesquisemais.com.br", role=role, **extra)


def auth(user: User) -> dict[str, str]:
    # quem não tem autenticador só entra por Google ou Microsoft
    sso = user.mfaEnabledAt is None
    return {"Authorization": f"Bearer {create_access_token(user.id, via_sso=sso)}"}


def reset(client: TestClient, editor: User, target: User, code: str | None = None) -> Any:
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
    gone = person(make_user, status="inactive")
    # o e-mail que não existe e o da conta desativada recebem a mesma resposta, sem aviso a
    # ninguém; o pedido é gravado igual, para o tempo da resposta não dizer se a conta existe
    assert client.post(FORGOT, json={"email": "ninguem@x.com"}).status_code == 204
    assert client.post(FORGOT, json={"email": gone.email}).status_code == 204
    assert db_session.query(Notification).count() == 0
    anonymous = db_session.query(LoginEvent).filter_by(reason="password_reset_requested")
    assert [e.user_id for e in anonymous] == [None, None]

    assert client.post(FORGOT, json={"email": ana.email.upper()}).status_code == 204
    notices = db_session.query(Notification).filter_by(type="password_reset_request").all()
    assert sorted(n.user_id for n in notices) == sorted([admin.id, boss.id])
    # o pedido é anônimo: o aviso não diz que foi a pessoa, e diz onde agir
    assert {(n.title, n.link) for n in notices} == {
        (f"Pedido de senha nova para {ana.name}, feito na tela de login", "/acessos")
    }
    assert all("use o botão Senha na linha dela" in (n.body or "") for n in notices)
    # o pedido repetido na mesma hora não enche os avisos, e não conta como erro de login
    assert client.post(FORGOT, json={"email": ana.email}).status_code == 204
    assert db_session.query(Notification).count() == 2
    event = db_session.query(LoginEvent).filter_by(user_id=ana.id).one()
    assert (event.reason, event.emailHash) == ("password_reset_requested", None)

    limiter.reset()  # o limite de 5 pedidos por hora tem teste próprio
    # a senha de um admin, e a de quem ainda não tem autenticador, só o super admin redefine
    for other in (person(make_user, "admin"), person(make_user, mfa=False)):
        before = db_session.query(Notification).count()
        client.post(FORGOT, json={"email": other.email})
        new = db_session.query(Notification).order_by(Notification.id).all()[before:]
        assert [n.user_id for n in new] == [boss.id]

    # a de super admin só pelo comando do servidor: o aviso aos outros super admins diz isso
    before = db_session.query(Notification).count()
    client.post(FORGOT, json={"email": boss.email})
    assert db_session.query(Notification).count() == before  # o único super admin é ele
    other_boss = person(make_user, "superadmin")
    client.post(FORGOT, json={"email": other_boss.email})
    warned = db_session.query(Notification).order_by(Notification.id).all()[before:]
    assert [n.user_id for n in warned] == [boss.id]
    assert "make redefinir-senha" in (warned[0].body or "")


def test_the_forgot_request_has_a_limit_per_hour(client: TestClient) -> None:
    answers = [client.post(FORGOT, json={"email": "ninguem@x.com"}) for _ in range(6)]
    assert [a.status_code for a in answers] == [204, 204, 204, 204, 204, 429]


def test_the_admin_gets_a_temporary_password_once_and_the_person_changes_it(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    admin = person(make_user, "admin")
    ana = person(make_user)
    answer = reset(client, admin, ana)
    assert answer.status_code == 200, answer.text
    temporary = answer.json()["temporaryPassword"]
    assert validate_password_strength(temporary) == temporary
    db_session.expire_all()
    saved = db_session.get(User, ana.id)
    assert saved is not None and saved.mustChangePassword
    assert verify_password(temporary, saved.passwordHash)
    assert not verify_password(PASSWORD, saved.passwordHash)  # a esquecida deixa de valer
    assert saved.mfaEnabledAt is not None  # o autenticador continua
    event = db_session.query(LoginEvent).filter_by(user_id=ana.id).one()
    assert event.reason == "password_reset"
    history = db_session.query(RecordEvent).filter_by(kind=people.PASSWORD_KIND).one()
    assert (history.record_id, history.user_id, history.text) == (
        ana.id,
        admin.id,
        f"Redefiniu a senha de {ana.name}",
    )
    # o próximo login pede a senha nova antes do código
    login = client.post("/auth/token", data={"username": ana.email, "password": temporary})
    assert login.status_code == 200 and login.json()["password_change_required"] is True


def test_who_cannot_reset_a_password(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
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
        # o admin que entrou pelo Google sem autenticador não redefine (a exceção da Q20 é só
        # da baixa)
        (reset(client, person(make_user, "admin", mfa=False), ana), 403, NEEDS_AUTHENTICATOR),
        # quem vê só algumas empresas não redefine a de quem vê todas
        (
            reset(client, restricted(db_session, person(make_user, "admin")), ana),
            409,
            people.SEES_MORE,
        ),
        # quem ainda não tem autenticador: só o super admin
        (
            reset(client, person(make_user, "admin"), person(make_user, mfa=False)),
            409,
            people.NO_AUTHENTICATOR_YET,
        ),
    ]
    for answer, status_code, detail in refusals:
        assert (answer.status_code, answer.json()["detail"]) == (status_code, detail)
    # nenhuma recusa trocou a senha
    db_session.expire_all()
    assert verify_password(PASSWORD, db_session.get(User, ana.id).passwordHash)  # type: ignore[union-attr]
    assert db_session.query(RecordEvent).filter_by(kind=people.PASSWORD_KIND).count() == 0
    # quem é do financeiro não redefine a senha de ninguém
    forbidden = reset(client, person(make_user), ana)
    assert (forbidden.status_code, forbidden.json()["detail"]) == (
        403,
        "Acesso de administrador é necessário",
    )
    missing = client.post(
        "/admin/pessoas/999999/senha",
        json={"code": pyotp.TOTP(TOTP_SECRET).now()},
        headers=auth(person(make_user, "admin")),
    )
    assert (missing.status_code, missing.json()["detail"]) == (404, "Pessoa não encontrada")
    # o super admin redefine a de um admin e a de quem ainda não tem autenticador
    assert reset(client, person(make_user, "superadmin"), other_admin).status_code == 200
    assert (
        reset(client, person(make_user, "superadmin"), person(make_user, mfa=False)).status_code
        == 200
    )


def restricted(db: Session, user: User) -> User:
    """O admin que vê só uma empresa (a lista é a do texto guardado)."""
    user.companyAccessText = "1"
    db.commit()
    return user


def test_a_refusal_does_not_spend_the_code_and_the_list_shows_who_can_reset(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    admin = person(make_user, "admin")
    other_admin = person(make_user, "admin")
    ana = person(make_user)
    code = pyotp.TOTP(TOTP_SECRET).now()
    assert reset(client, admin, other_admin, code=code).status_code == 409
    assert reset(client, admin, ana, code=code).status_code == 200  # o mesmo código ainda vale

    newcomer = person(make_user, mfa=False)
    rows = {r["id"]: r for r in client.get("/admin/pessoas", headers=auth(admin)).json()["people"]}
    assert (rows[ana.id]["canResetPassword"], rows[newcomer.id]["canResetPassword"]) == (
        True,
        False,
    )
    rows = {
        r["id"]: r
        for r in client.get(
            "/admin/pessoas", headers=auth(restricted(db_session, person(make_user, "admin")))
        ).json()["people"]
    }
    assert rows[ana.id]["canResetPassword"] is False
