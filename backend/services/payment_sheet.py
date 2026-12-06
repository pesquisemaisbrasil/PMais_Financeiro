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
from datetime import UTC, datetime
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


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _row(
    person: _Person, there: SheetPerson | None, previous: datetime | None
) -> tuple[Decimal | None, str]:
    """O valor a pagar da linha (vazio na que não se paga, que fica fora do Total) e o texto da
    coluna Atenção."""
    found = []
    amount: Decimal | None = person.amount
    if there is None or not there.payable:
        amount = None
        found.append(
            f"O Connect não tem nada a pagar a esta pessoa ({format_brl(person.amount)} na conta): "
            "confira antes de pagar"
            if there is None
            else f"Saldo negativo no Connect ({format_brl(person.amount)} na conta): não pagar"
        )
    else:
        if there.to_pay < person.amount:
            found.append(
                f"O Connect tem {format_brl(there.to_pay)} a pagar a esta pessoa no projeto: "
                "confira antes de pagar"
            )
        if not there.pix_key:
            found.append("Sem chave Pix no Connect")
        elif previous and there.pix_key_updated_at and _utc(there.pix_key_updated_at) > previous:
            changed = _utc(there.pix_key_updated_at).astimezone(SAO_PAULO_TZ)
            found.append(f"Chave Pix trocada em {changed:%d/%m/%Y}, depois da planilha anterior")
    if person.invoice_pending:
        found.append("NF pendente")
    return amount, "; ".join(found)


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _filename(code: str, due: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", code).strip("-") or "projeto"
    return f"pagamento-PRJ-{safe}-{due}.xlsx"


def _locked(db: Session, payable_id: int) -> Payable:
    payable = (
        db.query(Payable).filter_by(id=payable_id).with_for_update().populate_existing().first()
    )
    if payable is None:
        raise PayableNotFound
    return payable


def build(db: Session, connect: ConnectGateway, payable_id: int, user: User) -> tuple[str, bytes]:
    """O arquivo (nome e bytes) da planilha de pagamento da conta. `ConnectWritesOff` antes da
    virada, `ConnectRateLimited` no teto de chaves do Connect."""
    _payable(db, payable_id)
    payable = _locked(db, payable_id)
    people = _people(payable)
    if not people:
        raise PayableConflict(NOTHING_TO_PAY)
    connect_id = int(payable.importKey.split(":")[1])
    project = db.query(Project).filter_by(connect_project_id=connect_id).first()
    project_label = f"PRJ-{project.code} {project.title}" if project else f"PRJ-{connect_id}"
    file_code = project.code if project else str(connect_id)
    due = payable.dueDate
    user_id, user_name = user.id, user.name
    previous = _utc(payable.sheetGeneratedAt) if payable.sheetGeneratedAt else None
    # Gravada ANTES de pedir as chaves: a troca de chave durante a geração (aviso com hora depois
    # desta) marca a conta, porque esta planilha pode ter a chave velha (revisão de 04/12)
    started = datetime.now(UTC)
    payable.sheetGeneratedAt = started
    db.commit()  # nada de chamada ao Connect com transação aberta

    try:
        there = {
            p.interviewer_id: p
            for p in connect.payment_sheet_keys(connect_id, sorted(people), user_id, user_name)
        }
    except BaseException:
        # nenhuma planilha saiu: a conta volta a dizer quando foi a última de verdade
        db.rollback()
        payable = _locked(db, payable_id)
        if payable.sheetGeneratedAt is not None and _utc(payable.sheetGeneratedAt) == started:
            payable.sheetGeneratedAt = previous
        db.commit()
        raise
    rows = []
    for interviewer_id, person in sorted(
        people.items(), key=lambda pair: (pair[1].name.casefold(), pair[0])
    ):
        found = there.get(interviewer_id)
        key = found.pix_key if found and found.payable else None
        kind = PIX_TYPES.get(found.pix_type or "", "") if key and found else ""
        amount, warning = _row(person, found, previous)
        rows.append([person.name, kind, key or "", amount, due, project_label, warning])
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

    payable = _locked(db, payable_id)
    # a planilha nova tem as chaves e os valores de agora: some a marca de planilha desatualizada
    # de antes dela; a que veio depois (chave trocada durante a geração) fica
    if payable.sheetStaleAt is not None and _utc(payable.sheetStaleAt) <= started:
        payable.sheetStaleAt = None
    payable.events.append(
        PayableEvent(
            user_id=user_id,
            text=(
                f"Gerou a planilha de pagamento: {_plural(len(rows), 'pessoa', 'pessoas')}, "
                f"{_plural(keys, 'chave Pix', 'chaves Pix')} do P+ Connect (a planilha não fica "
                "guardada)"
            )[:500],
        )
    )
    db.commit()
    # só números: nada de nome, chave ou valor no log
    logger.info(
        "Planilha de pagamento da conta %s: %d pessoas, %d chaves", payable_id, len(rows), keys
    )
    return _filename(file_code, due.isoformat()), content
