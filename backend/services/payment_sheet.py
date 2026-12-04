"""Planilha de pagamento da conta Do Connect (spec pagamentos-a-pagar, fase 3 da integração).

Uma linha por pessoa da conta (projeto × data de pagamento) ainda sem baixa: o valor é o da conta
(entrevistas e adiantamento somados, um Pix por pessoa). A chave Pix completa vem do Connect na
hora (`payment-sheet/with-pix`, só as pessoas da conta) e fica só em memória até o arquivo sair:
a planilha não é guardada nem anexada. O Connect diz também quanto falta pagar à pessoa no
projeto inteiro; se for menos que o valor da conta, a linha sai com o aviso para conferir.

- Travada até a virada (`CONNECT_WRITES_ENABLED`): cada chave entra na trilha do titular no
  Connect, com quem pediu (`onBehalfOf`).
- O histórico da conta registra quem gerou, quando e quantas chaves vieram. Nome, chave e valor
  nunca vão para o log.
- Nenhuma chamada ao Connect com transação aberta.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from core import xlsx
from core.text import SAO_PAULO_TZ, format_brl
from models.payable import Payable, PayableEvent
from models.reference import Project
from models.user import User
from services.batches import PayableNotFound
from services.connect_gateway import ConnectGateway, SheetPerson
from services.payable import PayableConflict

logger = logging.getLogger(__name__)

HEADERS = (
    "Nome",
    "Tipo de chave Pix",
    "Chave Pix",
    "Valor a pagar (R$)",
    "Previsão de pagamento",
    "Projeto",
    "Atenção",
)
PIX_TYPES = {
    "cpf": "CPF",
    "cnpj": "CNPJ",
    "email": "E-mail",
    "phone": "Celular",
    "random": "Chave aleatória",
}
NOT_CONNECT = "Só a conta Do Connect tem planilha de pagamento"
NOTHING_TO_PAY = "Ninguém a pagar nesta conta: as pessoas dela já têm baixa"
CLOSED = "Conta cancelada ou excluída não tem planilha de pagamento"


@dataclass
class _Person:
    name: str = field(repr=False)
    amount: Decimal = Decimal("0")
    invoice_pending: bool = False


def _payable(db: Session, payable_id: int) -> Payable:
    payable = db.get(Payable, payable_id)
    if payable is None:
        raise PayableNotFound
    if payable.origin != "connect" or not payable.importKey:
        raise PayableConflict(NOT_CONNECT)
    if payable.canceledAt is not None or payable.deletedAt is not None:
        raise PayableConflict(CLOSED)
    return payable


def _people(payable: Payable) -> dict[int, _Person]:
    """As pessoas da conta sem baixa, com as linhas somadas (entrevistas e adiantamento)."""
    people: dict[int, _Person] = {}
    for item in payable.items:
        if item.paidOn is not None or item.connect_interviewer_id is None:
            continue
        person = people.setdefault(int(item.connect_interviewer_id), _Person(item.name))
        person.amount += Decimal(item.amount)
        person.invoice_pending |= item.documentType == "NF" and item.invoiceStatus == "Pendente"
    return people


def _warnings(person: _Person, there: SheetPerson | None) -> str:
    found = []
    if there is None:
        found.append("O Connect não tem nada a pagar a esta pessoa: confira antes de pagar")
    elif not there.payable:
        found.append("Saldo negativo no Connect: não pagar")
    else:
        if there.to_pay < person.amount:
            found.append(
                f"O Connect tem {format_brl(there.to_pay)} a pagar a esta pessoa no projeto: "
                "confira antes de pagar"
            )
        if not there.pix_key:
            found.append("Sem chave Pix no Connect")
    if person.invoice_pending:
        found.append("NF pendente")
    return "; ".join(found)


def _filename(code: str, due: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", code).strip("-") or "projeto"
    return f"pagamento-PRJ-{safe}-{due}.xlsx"


def build(db: Session, connect: ConnectGateway, payable_id: int, user: User) -> tuple[str, bytes]:
    """O arquivo (nome e bytes) da planilha de pagamento da conta. `ConnectWritesOff` antes da
    virada, `ConnectRateLimited` no teto de chaves do Connect."""
    payable = _payable(db, payable_id)
    people = _people(payable)
    if not people:
        raise PayableConflict(NOTHING_TO_PAY)
    connect_id = int(payable.importKey.split(":")[1])
    project = db.query(Project).filter_by(connect_project_id=connect_id).first()
    project_label = f"PRJ-{project.code} {project.title}" if project else f"PRJ-{connect_id}"
    due = payable.dueDate
    user_id, user_name = user.id, user.name
    db.commit()  # nada de chamada ao Connect com transação aberta

    there = {
        p.interviewer_id: p
        for p in connect.payment_sheet_keys(connect_id, sorted(people), user_id, user_name)
    }
    rows = []
    for interviewer_id, person in sorted(
        people.items(), key=lambda pair: (pair[1].name.casefold(), pair[0])
    ):
        found = there.get(interviewer_id)
        key = found.pix_key if found and found.payable else None
        kind = PIX_TYPES.get(found.pix_type or "", "") if key and found else ""
        rows.append(
            [
                person.name,
                kind,
                key or "",
                person.amount,
                due,
                project_label,
                _warnings(person, found),
            ]
        )
    keys = sum(1 for row in rows if row[2])
    now = datetime.now(SAO_PAULO_TZ)
    content = xlsx.build_xlsx(
        sheet="A pagar",
        title=(
            f"Planilha de pagamento · {project_label} · pagamento em {due:%d/%m/%Y} · "
            f"gerada em {now:%d/%m/%Y %H:%M} por {user_name}"
        ),
        headers=HEADERS,
        rows=rows,
        total_columns=(3,),
    )

    payable = db.get(Payable, payable_id)
    assert payable is not None
    payable.events.append(
        PayableEvent(
            user_id=user_id,
            text=(
                f"Gerou a planilha de pagamento: {len(rows)} pessoas, {keys} chaves Pix do "
                "P+ Connect (a planilha não fica guardada)"
            )[:500],
        )
    )
    db.commit()
    # só números: nada de nome, chave ou valor no log
    logger.info(
        "Planilha de pagamento da conta %s: %d pessoas, %d chaves", payable_id, len(rows), keys
    )
    return _filename(project.code if project else str(connect_id), due.isoformat()), content
