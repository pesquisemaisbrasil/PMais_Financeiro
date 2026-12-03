"""`make conferir-connect`: lê o P+ Connect configurado no `deploy/.env`, só leitura
(`services/connect_prod_check.py`, ADR 0031).

Roda dentro do container da API, que já tem `CONNECT_BASE_URL`, `CONNECT_CLIENT_ID` e
`CONNECT_CLIENT_SECRET`. O token sai só com escopos de leitura e o cliente fica com a escrita
travada: nada é baixado, desfeito, devolvido nem pedido com a chave completa. Não grava nada no
Financeiro e não mostra dado pessoal (só contagens, somas por projeto e situação).
"""

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import main as _app  # noqa: E402,F401 (registra todos os modelos, como o app)
from core.config import (  # noqa: E402
    CONNECT_BASE_URL,
    CONNECT_CLIENT_ID,
    CONNECT_CLIENT_SECRET,
    ENVIRONMENT,
)
from db.connection import SessionLocal  # noqa: E402
from services.connect_http import HttpConnect  # noqa: E402
from services.connect_prod_check import READ_SCOPES, ProdCheck  # noqa: E402


def main() -> int:
    missing = [
        name
        for name, value in (
            ("CONNECT_BASE_URL", CONNECT_BASE_URL),
            ("CONNECT_CLIENT_ID", CONNECT_CLIENT_ID),
            ("CONNECT_CLIENT_SECRET", CONNECT_CLIENT_SECRET),
        )
        if not value
    ]
    if missing:
        print(f"Faltam no deploy/.env: {', '.join(missing)} (depois, make subir)")
        return 2
    try:
        connect = HttpConnect(
            CONNECT_BASE_URL,
            CONNECT_CLIENT_ID,
            CONNECT_CLIENT_SECRET,
            production=ENVIRONMENT == "production",
            scope=READ_SCOPES,
            writes_enabled=False,
        )
    except ValueError as exc:
        print(f"Recusado: {exc}")
        return 2
    print(f"Conferência do P+ Connect em {connect.base_url} (só leitura, sem dado pessoal)")
    db = SessionLocal()
    try:
        check = ProdCheck(connect, db)
        lines = check.run()
    finally:
        db.rollback()  # só leitura: nada a gravar
        db.close()
    for line in lines:
        print(("  [ok]   " if line.ok else "  [ERRO] ") + line.text)
    if check.failed:
        print("Algo falhou. Veja o DEPLOY.md, seção do P+ Connect.")
        return 1
    print("Tudo certo: nada foi escrito no Connect nem no Financeiro.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
