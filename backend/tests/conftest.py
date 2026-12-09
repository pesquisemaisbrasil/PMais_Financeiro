import base64
import os
from collections.abc import Callable, Generator
from datetime import UTC, datetime

os.environ.setdefault("SECRET_KEY", "test-secret-key-com-pelo-menos-32-caracteres")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("ENCRYPTION_KEY", base64.b64encode(b"0" * 32).decode())
os.environ.setdefault("PIX_SECRET_KEY", "test-pix-secret-key-com-pelo-menos-32-caracteres")
# o TestClient fala http: com Secure, o cookie não voltaria (tem teste próprio do atributo)
os.environ.setdefault("REFRESH_COOKIE_SECURE", "false")
# Google e Microsoft sempre simulados, mesmo que o backend/.env da máquina tenha as chaves.
for _key in (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "MICROSOFT_CLIENT_ID",
    "MICROSOFT_CLIENT_SECRET",
    "MICROSOFT_TENANT_ID",
    # o Connect de verdade e o despachante nunca entram nos testes, mesmo com o .env da máquina
    "CONNECT_BASE_URL",
    "CONNECT_CLIENT_ID",
    "CONNECT_CLIENT_SECRET",
    "CONNECT_MODE",
    "CONNECT_WRITES_ENABLED",
    "CONNECT_WEBHOOK_SECRET",
    # a consulta de CNPJ de verdade (BrasilAPI) também não: cada teste liga o que precisa
    "CNPJ_LOOKUP_MODE",
    # e a busca de feriados (BrasilAPI) idem
    "HOLIDAYS_LOOKUP_MODE",
    # o cofre de arquivos de verdade (MinIO) também nunca entra nos testes
    "FILES_MODE",
    "FILES_ENDPOINT_URL",
    "FILES_ACCESS_KEY",
    "FILES_SECRET_KEY",
    "FILES_MASTER_KEY",
):
    os.environ[_key] = ""
os.environ["PAYMENT_DISPATCH_SECONDS"] = "0"
# e a busca periódica dos projetos do Connect (ADR 0031): cada teste chama a rodada que quer
os.environ["CONNECT_PROJECTS_SYNC_SECONDS"] = "0"
# e o feed de eventos do Connect (fase 2): cada teste chama a rodada que quer
os.environ["CONNECT_FEED_SECONDS"] = "0"
# e a folha do Connect (03/12): desligada, como no servidor; o teste que a quer liga na chamada
os.environ["CONNECT_PAYROLL_ENABLED"] = "false"
# sem a data de corte a folha não roda: cada teste passa a sua
os.environ["CONNECT_PAYROLL_FROM"] = ""
# Navegador liberado desligado nos testes em geral: eles limpam os cookies para simular uma sessão
# nova, e isso viraria um navegador novo. tests/test_navegador_liberado.py liga e cobre a regra.
os.environ["DEVICE_APPROVAL_ENABLED"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from core.crypto import encrypt_payload  # noqa: E402
from core.limiter import limiter  # noqa: E402
from core.security import hash_password  # noqa: E402
from db.connection import Base, get_db  # noqa: E402
from main import app  # noqa: E402
from models.login_event import LoginEvent  # noqa: E402,F401
from models.mfa_recovery_code import MfaRecoveryCode  # noqa: E402,F401
from models.payable import Payable  # noqa: E402,F401
from models.receipt import ReceiptBatch  # noqa: E402,F401
from models.receivable import Receivable  # noqa: E402,F401
from models.refresh_token import RefreshToken  # noqa: E402,F401
from models.user import User  # noqa: E402
from services import integration_calls  # noqa: E402

PASSWORD = "Str0ng!Pass"
TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


@pytest.fixture(autouse=True)
def no_call_log_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """A thread que grava `integration_call_logs` usaria o banco global dos testes (SQLite em
    memória, uma conexão só) junto com o teste: nenhum teste a sobe de verdade."""
    monkeypatch.setattr(integration_calls, "_start_writer", lambda: None)


@pytest.fixture
def everything_approved(monkeypatch: pytest.MonkeyPatch) -> None:
    """Para os testes de como a conta Do Connect segue o espelho: todo lançamento já foi aprovado
    na Conferência do Connect. A aprovação em si está em test_conferencia_do_connect.py."""
    from services import connect_payroll

    monkeypatch.setattr(connect_payroll, "approved", lambda row: True)


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    limiter.reset()
    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(db_session: Session) -> Callable[..., User]:
    def _make_user(
        email: str = "ana@pesquisemais.com.br",
        role: str = "financeiro",
        status: str = "active",
        mfa: bool = True,
    ) -> User:
        user = User(
            name="Ana", email=email, passwordHash=hash_password(PASSWORD), role=role, status=status
        )
        db_session.add(user)
        db_session.commit()
        if mfa:
            user.totpSecretEncrypted = encrypt_payload(
                TOTP_SECRET, f"users:totpSecretEncrypted:{user.id}"
            )
            user.mfaEnabledAt = datetime.now(UTC)
            db_session.commit()
        return user

    return _make_user
