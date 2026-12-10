"""Cadastrar pessoas e definir o nível pela tela (07/12/2026, pedido do Bruno: "só super admins
podem cadastrar novos usuários"). Em Acessos, o super admin cadastra nome, e-mail e nível (Usuário
ou Admin); o sistema gera uma senha provisória, mostrada uma vez, que a pessoa troca no primeiro
login antes de cadastrar o autenticador. O nível também muda pela tela, só pelo super admin; o de
super admin continua no comando do servidor (make definir-nivel)."""

import itertools
from collections.abc import Callable
from typing import Any

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.reauth import NEEDS_AUTHENTICATOR
from core.security import verify_password
from models.login_event import LoginEvent
from models.reference import RecordEvent
from models.user import User
from schemas.user import validate_password_strength
from services import people
from services.auth import create_access_token
from tests.conftest import TOTP_SECRET

PEOPLE = "/admin/pessoas"
_emails = itertools.count(1)


def person(make_user: Callable[..., User], role: str = "financeiro", **extra: Any) -> User:
    return make_user(email=f"gente{next(_emails)}@pesquisemais.com.br", role=role, **extra)


def auth(user: User) -> dict[str, str]:
    # quem não tem autenticador só entra por Google ou Microsoft
    sso = user.mfaEnabledAt is None
    return {"Authorization": f"Bearer {create_access_token(user.id, via_sso=sso)}"}


def new_person(client: TestClient, editor: User, **body: Any) -> Any:
    payload = {"name": "Bia Souza", "role": "financeiro", "code": pyotp.TOTP(TOTP_SECRET).now()}
    payload["email"] = f"nova{next(_emails)}@pesquisemais.com.br"
    return client.post(PEOPLE, json={**payload, **body}, headers=auth(editor))


def set_role(client: TestClient, editor: User, target: User | int, role: str, **body: Any) -> Any:
    target_id = target if isinstance(target, int) else target.id
    payload = {"role": role, "code": pyotp.TOTP(TOTP_SECRET).now(), **body}
    return client.put(f"{PEOPLE}/{target_id}/nivel", json=payload, headers=auth(editor))


def test_the_superadmin_adds_a_person_who_gets_a_temporary_password_once(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    boss = person(make_user, "superadmin")
    answer = new_person(
        client, boss, name="  Bia   Souza ", email=" Bia.Souza@Pesquisemais.com.br ", role="admin"
    )
    assert answer.status_code == 201, answer.text
    body = answer.json()
    temporary = body["temporaryPassword"]
    assert validate_password_strength(temporary) == temporary
    assert body["person"] == {
        "id": body["person"]["id"],
        "name": "Bia Souza",
        "email": "bia.souza@pesquisemais.com.br",
        "role": "admin",
        "roleLabel": "Admin",
        "blockedScreens": [],
        "canEdit": True,
        "companyIds": None,
        "canEditCompanies": True,
        "canChangeRole": True,
        # ainda sem autenticador: só o super admin redefine a senha dela
        "canResetPassword": True,
        "canRemove": True,
    }
    saved = db_session.get(User, body["person"]["id"])
    assert saved is not None
    assert (saved.status, saved.mustChangePassword, saved.mfaEnabledAt) == ("active", True, None)
    assert verify_password(temporary, saved.passwordHash)
    event = db_session.query(RecordEvent).filter_by(kind=people.CREATED_KIND).one()
    assert (event.record_id, event.user_id, event.text) == (
        saved.id,
        boss.id,
        "Cadastrou Bia Souza como Admin",
    )
    login_event = db_session.query(LoginEvent).filter_by(user_id=saved.id).one()
    assert (login_event.reason, login_event.success) == ("account_created", False)

    # a pessoa entra com a provisória: o sistema pede a senha dela antes do autenticador
    login = client.post("/auth/token", data={"username": saved.email, "password": temporary})
    assert login.status_code == 200 and login.json()["password_change_required"] is True

    # e aparece na lista, com o nível escolhido
    listing = client.get(PEOPLE, headers=auth(boss)).json()
    assert listing["canAddPeople"] is True
    assert {row["email"]: row["roleLabel"] for row in listing["people"]}[saved.email] == "Admin"


def test_who_cannot_add_a_person_and_what_is_refused(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    taken = person(make_user)
    gone = person(make_user, status="inactive")

    def boss() -> User:  # um super admin por pedido: cada código vale uma vez por pessoa
        return person(make_user, "superadmin")

    refusals = [
        # só o super admin cadastra
        (new_person(client, person(make_user, "admin")), 403, people.ONLY_SUPERADMIN),
        (new_person(client, person(make_user)), 403, people.ONLY_SUPERADMIN),
        # o e-mail já usado, também por uma conta desativada e em maiúsculas
        (new_person(client, boss(), email=taken.email.upper()), 409, people.EMAIL_TAKEN),
        (new_person(client, boss(), email=gone.email), 409, people.EMAIL_INACTIVE),
        (new_person(client, boss(), email="sem-arroba"), 422, people.BAD_EMAIL),
        (new_person(client, boss(), email="a@b"), 422, people.BAD_EMAIL),
        (new_person(client, boss(), name="   "), 422, people.NO_NAME),
        (new_person(client, boss(), name="B" * 121), 422, people.LONG_NAME),
        # o super admin não nasce pela tela: continua no comando do servidor
        (new_person(client, boss(), role="superadmin"), 422, people.BAD_ROLE),
        (new_person(client, boss(), role="dono"), 422, people.BAD_ROLE),
        (new_person(client, boss(), code="000000"), 422, "Código de verificação inválido"),
    ]
    for answer, status_code, detail in refusals:
        assert (answer.status_code, answer.json()["detail"]) == (status_code, detail)
    # nada foi cadastrado nem registrado
    assert db_session.query(User).filter(User.email.like("nova%")).count() == 0
    assert db_session.query(RecordEvent).filter_by(kind=people.CREATED_KIND).count() == 0
    # o admin vê a lista, mas não o cadastro
    listing = client.get(PEOPLE, headers=auth(person(make_user, "admin"))).json()
    assert listing["canAddPeople"] is False


def test_the_authenticator_is_required_and_a_refusal_does_not_spend_the_code(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    # o super admin que entrou pelo Google sem autenticador não cadastra nem muda nível
    # (a exceção da Q20 vale só para a baixa)
    sso_boss = person(make_user, "superadmin", mfa=False)
    ana = person(make_user)
    for answer in (
        new_person(client, sso_boss, code=None),
        set_role(client, sso_boss, ana, "admin", code=None),
    ):
        assert (answer.status_code, answer.json()["detail"]) == (403, NEEDS_AUTHENTICATOR)

    # o dado errado é recusado antes do código: o mesmo código vale no pedido corrigido
    boss = person(make_user, "superadmin")
    code = pyotp.TOTP(TOTP_SECRET).now()
    wrong = new_person(client, boss, email="sem-arroba", code=code)
    assert (wrong.status_code, wrong.json()["detail"]) == (422, people.BAD_EMAIL)
    assert new_person(client, boss, code=code).status_code == 201
    other_boss = person(make_user, "superadmin")
    code = pyotp.TOTP(TOTP_SECRET).now()
    assert set_role(client, other_boss, other_boss, "admin", code=code).status_code == 409
    assert set_role(client, other_boss, ana, "admin", code=code).status_code == 200
    db_session.expire_all()
    assert db_session.get(User, ana.id).role == "admin"  # type: ignore[union-attr]


def test_two_requests_with_the_same_email_at_once_keep_one_account(
    client: TestClient,
    db_session: Session,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    taken = person(make_user)
    # a conferência passou para os dois pedidos; o banco segura o segundo
    monkeypatch.setattr(people, "check_new", lambda db, name, email, role: (name, email))
    answer = new_person(client, person(make_user, "superadmin"), email=taken.email)
    assert (answer.status_code, answer.json()["detail"]) == (409, people.EMAIL_TAKEN)
    assert db_session.query(User).filter(User.email == taken.email).count() == 1


def test_the_superadmin_changes_the_level_and_it_counts_on_the_next_click(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    person(make_user, "admin")  # outro admin: Ana pode voltar a Usuário
    ana = person(make_user)
    # antes, Usuário não abre o Acessos
    assert client.get(PEOPLE, headers=auth(ana)).status_code == 403

    answer = set_role(client, person(make_user, "superadmin"), ana, "admin")
    assert answer.status_code == 200, answer.text
    assert (answer.json()["role"], answer.json()["roleLabel"]) == ("admin", "Admin")
    assert client.get(PEOPLE, headers=auth(ana)).status_code == 200  # vale na hora

    # o mesmo nível não muda nada nem enche o histórico
    assert set_role(client, person(make_user, "superadmin"), ana, "admin").status_code == 200
    assert set_role(client, person(make_user, "superadmin"), ana, "financeiro").status_code == 200
    assert client.get(PEOPLE, headers=auth(ana)).status_code == 403

    events = db_session.query(RecordEvent).filter_by(kind=people.ROLE_KIND, record_id=ana.id)
    assert [event.text for event in events.order_by(RecordEvent.id)] == [
        "Nível de Ana: Usuário → Admin",
        "Nível de Ana: Admin → Usuário",
    ]
    reasons = db_session.query(LoginEvent.reason).filter_by(user_id=ana.id).all()
    assert [reason for (reason,) in reasons] == ["role_changed", "role_changed"]


def test_who_cannot_change_a_level(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    boss = person(make_user, "superadmin")
    other_boss = person(make_user, "superadmin")
    ana = person(make_user)
    refusals = [
        (set_role(client, person(make_user, "admin"), ana, "admin"), 403, people.ONLY_SUPERADMIN),
        (set_role(client, person(make_user), ana, "admin"), 403, people.ONLY_SUPERADMIN),
        (set_role(client, boss, boss, "admin"), 409, people.OWN_ROLE),
        (
            set_role(client, person(make_user, "superadmin"), other_boss, "admin"),
            409,
            people.NOT_YOUR_ROLE,
        ),
        (
            set_role(client, person(make_user, "superadmin"), ana, "superadmin"),
            422,
            people.BAD_ROLE,
        ),
        (
            set_role(client, person(make_user, "superadmin"), ana, "admin", code="000000"),
            422,
            "Código de verificação inválido",
        ),
        (
            set_role(client, person(make_user, "superadmin"), 999999, "admin"),
            404,
            "Pessoa não encontrada",
        ),
        (
            set_role(
                client,
                person(make_user, "superadmin"),
                person(make_user, status="inactive"),
                "admin",
            ),
            404,
            "Pessoa não encontrada",
        ),
    ]
    for answer, status_code, detail in refusals:
        assert (answer.status_code, answer.json()["detail"]) == (status_code, detail)
    db_session.expire_all()
    assert db_session.get(User, ana.id).role == "financeiro"  # type: ignore[union-attr]
    # na lista, o super admin muda o nível de quem não é super admin, e não o próprio
    rows = {row["id"]: row for row in client.get(PEOPLE, headers=auth(boss)).json()["people"]}
    assert (rows[ana.id]["canChangeRole"], rows[boss.id]["canChangeRole"]) == (True, False)
    assert rows[other_boss.id]["canChangeRole"] is False


def test_the_last_admin_is_not_demoted(
    client: TestClient, db_session: Session, make_user: Callable[..., User]
) -> None:
    vivi = person(make_user, "admin")
    answer = set_role(client, person(make_user, "superadmin"), vivi, "financeiro")
    assert (answer.status_code, answer.json()["detail"]) == (409, people.LAST_ADMIN)
    db_session.expire_all()
    assert db_session.get(User, vivi.id).role == "admin"  # type: ignore[union-attr]
    # com outro admin ativo, pode
    person(make_user, "admin")
    assert set_role(client, person(make_user, "superadmin"), vivi, "financeiro").status_code == 200
