"""Reativa, pelo servidor, uma conta removida em Acessos (10/12/2026).

Uso:
    python scripts/reativar_conta.py --email ana@pesquisemais.com.br

Remover desativa a conta sem apagar: o nível, as telas, as empresas, o autenticador e o histórico
continuam. Reativar devolve o acesso como estava; as sessões abertas já caíram na remoção, então a
pessoa entra de novo com a senha e o código dela. Fica em login_events como `account_reactivated`.
"""

import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from db.connection import SessionLocal  # noqa: E402
from models.user import User  # noqa: E402
from services.auth import normalize_email  # noqa: E402
from services.login_events import record_login_event  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == normalize_email(args.email)).first()
        if user is None:
            sys.exit("Nenhuma conta com esse e-mail")
        if user.status == "active":
            sys.exit("Essa conta já está ativa")
        user.status = "active"
        db.commit()
        record_login_event(db, user_id=user.id, success=False, reason="account_reactivated")
        print("Conta reativada. A pessoa entra com a senha e o código do autenticador dela.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
