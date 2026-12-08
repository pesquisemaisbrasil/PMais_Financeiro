"""`make chamadas-connect [HORAS=24]`: resume as chamadas da integração com o P+ Connect das
últimas horas (`integration_call_logs`, fase 5): quantas por rota e resposta, o tempo médio e a
mais lenta, e as últimas falhas com o `requestId`. Só lê; a tabela não tem corpo, parâmetros nem
dado pessoal.
"""

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import main as _app  # noqa: E402,F401 (registra todos os modelos, como o app)
from db.connection import SessionLocal  # noqa: E402
from services import integration_calls  # noqa: E402

MAX_HOURS = 24 * 90  # o registro guarda 90 dias


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--horas", type=int, default=24, help="quantas horas para trás (padrão 24)")
    hours = parser.parse_args(argv).horas
    if not 1 <= hours <= MAX_HOURS:
        print(f"HORAS vai de 1 a {MAX_HOURS} (o registro guarda 90 dias)")
        return 2
    since = datetime.now(UTC) - timedelta(hours=hours)
    db = SessionLocal()
    try:
        lines = integration_calls.summary(db, since)
        failures = integration_calls.recent_failures(db, since)
    finally:
        db.rollback()  # só leitura
        db.close()
    print(integration_calls.report(lines, hours, failures))
    return 0


if __name__ == "__main__":
    sys.exit(main())
