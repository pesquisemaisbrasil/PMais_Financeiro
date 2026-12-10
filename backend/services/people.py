"""As pessoas do Financeiro, as telas bloqueadas (Bruno, 19/11/2026) e as empresas que cada uma
vê (27/11/2026).

Admin muda só as de usuário; super admin, também as de admin. Ninguém mexe nas próprias nem nas de
um super admin. As empresas, só quem vê todas muda. Cada troca fica no histórico (`record_events`,
kinds `userScreens` e `userCompanies`).

Cadastrar pessoas e mudar o nível (07/12/2026, Bruno): só o super admin, e só para Usuário ou
Admin; o super admin continua no comando do servidor (`make definir-nivel`). Kinds `userCreated` e
`userRole`. Remover (10/12/2026, Bruno): também só o super admin; a conta fica desativada, com o
histórico, e volta pelo `make reativar-conta`. Kind `userRemoved`.

As rotas chamam primeiro as conferências (`check_new`, `check_role`, `check_reset`,
`check_remove`) e só depois pedem o código do autenticador: o código não é gasto à toa num dado
errado (revisão de 07/12).
"""

import re
import secrets
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.permissions import ROLE_LABELS, SCREENS, SUPERADMIN
from core.security import hash_password
from models.reference import Company, RecordEvent
from models.refresh_token import RefreshToken
from models.trusted_browser import TrustedBrowser
from models.user import User
from schemas.user import validate_password_strength
from services import auth
from services.browsers import PENDING, REFUSED
from services.login_events import record_login_event
from services.payable import PayableConflict, PayableInvalid, PayableNotFound, lock_transaction_id

KIND = "userScreens"
COMPANIES_KIND = "userCompanies"
ONLY_FULL_ACCESS = "Só quem vê todas as empresas muda o acesso por empresa"
NOT_YOUR_COMPANIES = "Você não pode mudar as empresas desta pessoa"
OWN_COMPANIES = "Peça a outro administrador para mudar as suas empresas"
PICK_ONE = "Escolha ao menos uma empresa, ou Todas as empresas"
UNKNOWN_SCREEN = "Tela desconhecida"
NOT_YOURS = "Você não pode mudar as telas desta pessoa"
OWN = "Peça a outro administrador para mudar as suas telas"
PASSWORD_KIND = "userPassword"
OWN_PASSWORD = "Para a sua senha, peça a outro administrador"
NOT_YOUR_PASSWORD = "Você não pode redefinir a senha desta pessoa"
# revisão de 07/12: quem redefine não pode ganhar com isso o acesso a mais empresas, e quem ainda
# não tem autenticador ficaria com o de quem segura a senha provisória
SEES_MORE = "Essa pessoa vê empresas que você não vê: peça a quem vê todas"
NO_AUTHENTICATOR_YET = "Essa pessoa ainda não tem autenticador: peça ao super admin para redefinir"
CREATED_KIND = "userCreated"
ROLE_KIND = "userRole"
ONLY_SUPERADMIN = "Só o super admin cadastra, remove e muda o nível das pessoas"
# o super admin é provisório (19/11) e não nasce pela tela: make definir-nivel
SCREEN_ROLES = ("financeiro", "admin")
BAD_ROLE = "Escolha o nível: Usuário ou Admin"
NO_NAME = "Informe o nome da pessoa"
LONG_NAME = "O nome pode ter até 120 caracteres"
BAD_EMAIL = "E-mail inválido"
EMAIL_TAKEN = "Já existe uma pessoa com este e-mail"
EMAIL_INACTIVE = (
    "Esse e-mail é de uma conta removida. Para usar de novo, peça a reativação pelo comando do "
    "servidor"
)
LAST_ADMIN = "Não é possível remover o último administrador"
OWN_ROLE = "Peça a outro super admin para mudar o seu nível"
NOT_YOUR_ROLE = "O nível de um super admin só muda pelo comando do servidor"
REMOVED_KIND = "userRemoved"
OWN_REMOVAL = "Peça a outro super admin para remover a sua conta"
NOT_YOUR_REMOVAL = "Um super admin não é removido pela tela"
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# sem 0/O, 1/l/I: a senha provisória é ditada ou digitada por quem a recebe
_LOWER, _UPPER, _DIGITS, _SPECIAL = (
    "abcdefghjkmnpqrstuvwxyz",
    "ABCDEFGHJKLMNPQRSTUVWXYZ",
    "23456789",
    "!@#$%*+-",
)


def can_edit(editor: User, person: User) -> bool:
    if person.id == editor.id or person.role == SUPERADMIN:
        return False
    return person.role == "financeiro" or editor.role == SUPERADMIN


def can_change_role(editor: User, person: User) -> bool:
    return editor.role == SUPERADMIN and person.id != editor.id and person.role != SUPERADMIN


def _sees_more(person: User, editor: User) -> bool:
    """A pessoa vê alguma empresa que o editor não vê (None = todas)."""
    if editor.companyIds is None:
        return False
    return person.companyIds is None or not set(person.companyIds) <= set(editor.companyIds)


def can_reset(editor: User, person: User) -> bool:
    return (
        can_edit(editor, person)
        and not _sees_more(person, editor)
        and (person.mfaEnabledAt is not None or editor.role == SUPERADMIN)
    )


def _row(person: User, editor: User, last_admin: bool = False) -> dict[str, Any]:
    return {
        "id": person.id,
        "name": person.name,
        "email": person.email,
        "role": person.role,
        "roleLabel": ROLE_LABELS.get(person.role, person.role),
        "blockedScreens": person.blockedScreens,
        "canEdit": can_edit(editor, person),
        "companyIds": person.companyIds,
        "canEditCompanies": editor.companyIds is None and can_edit(editor, person),
        "canChangeRole": can_change_role(editor, person),
        "canResetPassword": can_reset(editor, person),
        # remover segue a regra do nível, e o último admin não sai (check_remove confere de novo)
        "canRemove": can_change_role(editor, person) and not last_admin,
    }


def listing(db: Session, editor: User) -> dict[str, Any]:
    people = (
        db.query(User)
        .filter(User.status == "active", User.role.in_(tuple(ROLE_LABELS)))
        .order_by(User.name, User.id)
        .all()
    )
    alone = sum(person.role == "admin" for person in people) == 1
    # o admin que vê só algumas empresas enxerga o nome só das dele (a lista já vem filtrada)
    companies = db.query(Company).filter(Company.active.is_(True)).order_by(Company.name)
    return {
        "screens": [{"id": key, "label": label} for key, label in SCREENS.items()],
        "companies": [{"id": c.id, "name": c.label} for c in companies],
        "people": [_row(person, editor, alone and person.role == "admin") for person in people],
        "canAddPeople": editor.role == SUPERADMIN,
    }


def set_screens(db: Session, person_id: int, blocked: list[str], editor: User) -> dict[str, Any]:
    if any(screen not in SCREENS for screen in blocked):
        raise PayableInvalid(UNKNOWN_SCREEN)
    person = db.query(User).filter(User.id == person_id).with_for_update().one_or_none()
    if person is None or person.status != "active" or person.role not in ROLE_LABELS:
        raise PayableNotFound
    if person.id == editor.id:
        raise PayableConflict(OWN)
    if not can_edit(editor, person):
        raise PayableConflict(NOT_YOURS)
    ordered = [screen for screen in SCREENS if screen in blocked]
    if ordered != person.blockedScreens:
        person.blockedScreensText = ",".join(ordered)
        names = ", ".join(SCREENS[screen] for screen in ordered) or "nenhuma"
        text = f"Telas bloqueadas de {person.name}: {names}"
        db.add(RecordEvent(kind=KIND, record_id=person.id, user_id=editor.id, text=text[:500]))
    db.commit()
    return _row(person, editor)


def set_companies(
    db: Session, person_id: int, company_ids: list[int] | None, editor: User
) -> dict[str, Any]:
    """As empresas que a pessoa vê: None é todas. Vale no próximo pedido dela."""
    if editor.companyIds is not None:
        raise PayableConflict(ONLY_FULL_ACCESS)
    person = db.query(User).filter(User.id == person_id).with_for_update().one_or_none()
    if person is None or person.status != "active" or person.role not in ROLE_LABELS:
        raise PayableNotFound
    if person.id == editor.id:
        raise PayableConflict(OWN_COMPANIES)
    if not can_edit(editor, person):
        raise PayableConflict(NOT_YOUR_COMPANIES)
    names = "todas"
    text = None
    if company_ids is not None:
        chosen = sorted(set(company_ids))
        if not chosen:
            raise PayableInvalid(PICK_ONE)
        found = db.query(Company).filter(Company.id.in_(chosen)).order_by(Company.name).all()
        if len(found) != len(chosen):
            raise PayableInvalid("Empresa não encontrada")
        text = ",".join(str(company_id) for company_id in chosen)
        names = ", ".join(company.label for company in found)
    if text != person.companyAccessText:
        person.companyAccessText = text
        event = f"Empresas de {person.name}: {names}"
        db.add(
            RecordEvent(
                kind=COMPANIES_KIND, record_id=person.id, user_id=editor.id, text=event[:500]
            )
        )
    db.commit()
    return _row(person, editor)


def _temporary_password(length: int = 12) -> str:
    picks = [secrets.choice(chars) for chars in (_LOWER, _UPPER, _DIGITS, _SPECIAL)]
    picks += [secrets.choice(_LOWER + _UPPER + _DIGITS) for _ in range(length - len(picks))]
    secrets.SystemRandom().shuffle(picks)
    return validate_password_strength("".join(picks))


def _person(db: Session, person_id: int, lock: bool) -> User:
    query = db.query(User).filter(User.id == person_id)
    person = (query.with_for_update() if lock else query).one_or_none()
    if person is None or person.status != "active" or person.role not in ROLE_LABELS:
        raise PayableNotFound
    return person


def check_reset(db: Session, person_id: int, editor: User, lock: bool = False) -> User:
    """O que recusa a redefinição. Mesma regra das telas (admin, a de usuário; super admin, também
    a de admin; a própria e a de super admin, não), e mais: quem vê só algumas empresas não
    redefine a de quem vê outras, e a de quem ainda não tem autenticador só o super admin."""
    person = _person(db, person_id, lock)
    if person.id == editor.id:
        raise PayableConflict(OWN_PASSWORD)
    if not can_edit(editor, person):
        raise PayableConflict(NOT_YOUR_PASSWORD)
    if _sees_more(person, editor):
        raise PayableConflict(SEES_MORE)
    if person.mfaEnabledAt is None and editor.role != SUPERADMIN:
        raise PayableConflict(NO_AUTHENTICATOR_YET)
    return person


def reset_password(db: Session, person_id: int, editor: User) -> str:
    """Redefinir a senha de quem esqueceu (06/12/2026), pela tela Acessos: o sistema gera uma
    senha provisória, devolvida uma vez só para o admin passar à pessoa. No próximo login ela cria
    a dela; o autenticador continua e as sessões abertas caem (services/auth.reset_password)."""
    person = check_reset(db, person_id, editor, lock=True)
    temporary = _temporary_password()
    text = f"Redefiniu a senha de {person.name}"
    db.add(RecordEvent(kind=PASSWORD_KIND, record_id=person.id, user_id=editor.id, text=text))
    auth.reset_password(db, person, temporary)  # grava junto e derruba as sessões
    # como o comando do servidor: fica no registro de acesso da pessoa, sem contar como erro
    record_login_event(db, user_id=person.id, success=False, reason="password_reset")
    return temporary


def check_new(db: Session, name: str, email: str, role: str) -> tuple[str, str]:
    """O que recusa o cadastro; devolve o nome e o e-mail arrumados."""
    name = " ".join(name.split())
    email = auth.normalize_email(email)
    if not name:
        raise PayableInvalid(NO_NAME)
    if len(name) > 120:
        raise PayableInvalid(LONG_NAME)
    if not _EMAIL.fullmatch(email):
        raise PayableInvalid(BAD_EMAIL)
    if role not in SCREEN_ROLES:
        raise PayableInvalid(BAD_ROLE)
    # a conta desativada também segura o e-mail: reativar não é cadastrar de novo
    taken = db.query(User.status).filter(User.email == email).first()
    if taken is not None:
        raise PayableConflict(EMAIL_TAKEN if taken[0] == "active" else EMAIL_INACTIVE)
    return name, email


def create_person(
    db: Session, name: str, email: str, role: str, editor: User
) -> tuple[dict[str, Any], str]:
    """Cadastrar pessoa pela tela (07/12/2026): só o super admin (a rota confere), com nível
    Usuário ou Admin. A senha é provisória, gerada aqui e devolvida uma vez só para o super admin
    passar à pessoa; o primeiro login pede a senha dela e depois o cadastro do autenticador, como a
    senha inicial do `make conta`. Telas e empresas começam liberadas: o super admin ajusta antes
    de passar a senha."""
    name, email = check_new(db, name, email, role)
    temporary = _temporary_password()
    person = User(
        name=name,
        email=email,
        passwordHash=hash_password(temporary),
        role=role,
        mustChangePassword=True,
    )
    db.add(person)
    try:
        db.flush()
    except IntegrityError as exc:  # o mesmo e-mail cadastrado ao mesmo tempo
        db.rollback()
        raise PayableConflict(EMAIL_TAKEN) from exc
    text = f"Cadastrou {name} como {ROLE_LABELS[role]}"
    db.add(RecordEvent(kind=CREATED_KIND, record_id=person.id, user_id=editor.id, text=text[:500]))
    db.commit()
    record_login_event(db, user_id=person.id, success=False, reason="account_created")
    return _row(person, editor), temporary


def check_role(db: Session, person_id: int, role: str, editor: User, lock: bool = False) -> User:
    """O que recusa a troca de nível. O último admin ativo não é rebaixado (Regra 5 do spec): o
    super admin é provisório (Q61) e, sem ele, ninguém mais liberaria computadores."""
    if role not in SCREEN_ROLES:
        raise PayableInvalid(BAD_ROLE)
    if lock:
        _lock_admins(db)
    person = _person(db, person_id, lock)
    if person.id == editor.id:
        raise PayableConflict(OWN_ROLE)
    if not can_change_role(editor, person):
        raise PayableConflict(NOT_YOUR_ROLE)
    if role != "admin" and _last_admin(db, person):
        raise PayableConflict(LAST_ADMIN)
    return person


def _lock_admins(db: Session) -> None:
    """Uma troca de nível ou remoção por vez: sem a trava, duas ao mesmo tempo (uma em cada um dos
    dois últimos admins) veem a outra pessoa ainda admin e deixam o sistema sem nenhum."""
    lock_transaction_id(db, "ultimo-admin")


def _last_admin(db: Session, person: User) -> bool:
    if person.role != "admin":
        return False
    others = db.query(User.id).filter(
        User.role == "admin", User.status == "active", User.id != person.id
    )
    return others.first() is None


def set_role(db: Session, person_id: int, role: str, editor: User) -> dict[str, Any]:
    """Mudar o nível pela tela (07/12/2026): só o super admin (a rota confere), entre Usuário e
    Admin. O nível é lido a cada pedido: vale no próximo clique da pessoa. Telas e empresas
    continuam como estavam."""
    person = check_role(db, person_id, role, editor, lock=True)
    if person.role == role:
        db.commit()
        return _row(person, editor)
    text = f"Nível de {person.name}: {ROLE_LABELS[person.role]} → {ROLE_LABELS[role]}"
    person.role = role
    db.add(RecordEvent(kind=ROLE_KIND, record_id=person.id, user_id=editor.id, text=text[:500]))
    db.commit()
    # como o comando do servidor (role_changed_server): no registro de acesso, sem contar como erro
    record_login_event(db, user_id=person.id, success=False, reason="role_changed")
    return _row(person, editor)


def check_remove(db: Session, person_id: int, editor: User, lock: bool = False) -> User:
    """O que recusa a remoção: a própria conta, a de um super admin e a do último admin ativo
    (Regra 5 do spec)."""
    if lock:
        _lock_admins(db)
    person = _person(db, person_id, lock)
    if person.id == editor.id:
        raise PayableConflict(OWN_REMOVAL)
    if not can_change_role(editor, person):
        raise PayableConflict(NOT_YOUR_REMOVAL)
    if _last_admin(db, person):
        raise PayableConflict(LAST_ADMIN)
    return person


def remove_person(db: Session, person_id: int, editor: User) -> None:
    """Remover pela tela (10/12/2026, pedido do Bruno): desativa a conta, sem apagar. O status é
    lido a cada pedido, então a pessoa sai no próximo clique; as sessões abertas caem (Regra 4).
    O nome continua no histórico do que ela fez."""
    person = check_remove(db, person_id, editor, lock=True)
    person.status = "inactive"
    db.query(RefreshToken).filter(
        RefreshToken.user_id == person.id, RefreshToken.revoked.is_(False)
    ).update({RefreshToken.revoked: True}, synchronize_session=False)
    # o pedido de computador que ainda esperava não pode ser liberado com a conta removida
    db.query(TrustedBrowser).filter(
        TrustedBrowser.user_id == person.id, TrustedBrowser.status == PENDING
    ).update(
        {
            TrustedBrowser.status: REFUSED,
            TrustedBrowser.decidedAt: datetime.now(UTC),
            TrustedBrowser.decided_by_user_id: editor.id,
        },
        synchronize_session=False,
    )
    text = f"Conta de {person.name} removida"
    db.add(RecordEvent(kind=REMOVED_KIND, record_id=person.id, user_id=editor.id, text=text[:500]))
    db.commit()
    record_login_event(db, user_id=person.id, success=False, reason="account_removed")
