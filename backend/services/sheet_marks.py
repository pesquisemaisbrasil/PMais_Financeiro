"""A planilha de pagamento desatualizada (fase 3 da integração, spec pagamentos-a-pagar).

A conta Do Connect que já teve a planilha baixada e mudou depois (uma chave Pix trocada no
Connect, o valor ou as pessoas, a conta cancelada pelo Connect) fica marcada, com uma linha no
histórico (sem nome) e um aviso para o financeiro com o projeto e a data. A planilha não fica
guardada, então a marca é da conta; baixar outra planilha a tira (services/payment_sheet.py).
"""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from models.payable import Payable, PayableEvent
from services.notifications import notify_finance


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def mark_outdated(db: Session, payable: Payable, when: datetime, history: str, notice: str) -> bool:
    """Marca a conta se a planilha dela foi baixada antes de `when` e ela ainda não está marcada.
    `history` vai para o histórico da conta e `notice` para o aviso. Devolve se marcou. Sem
    commit: vai na transação de quem chama."""
    generated = payable.sheetGeneratedAt
    if generated is None or _utc(generated) >= when or payable.sheetStaleAt is not None:
        return False
    payable.sheetStaleAt = when
    payable.events.append(PayableEvent(user_id=None, text=history[:500]))
    code = payable.allocations[0].project.code if payable.allocations else "?"
    notify_finance(
        db,
        "sheet_outdated",
        f"Planilha desatualizada: PRJ-{code} · pagamento em {payable.dueDate:%d/%m/%Y}",
        notice,
        f"/contas-a-pagar?conta={payable.id}",
    )
    return True
