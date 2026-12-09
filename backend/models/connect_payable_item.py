from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    func,
)

from db.connection import Base


class ConnectPayableItem(Base):
    """Entrevista ou adiantamento a pagar, espelhado do Connect. Sem nome nem chave Pix.

    Antes de virar conta, o item espera a aprovação do lançamento (projeto × vencimento) na
    Conferência do Connect (`services/connect_review.py`).

    O adiantamento (fase 1 da integração, 03/12) mora aqui também: a alocação do Pix, a fila da
    conciliação e a baixa tratam os dois do mesmo jeito; só o pedido ao Connect os separa
    (`interviewIds` e `advanceIds`).

    No handoff/04 esta tabela se chama `payable_items`, nome que já é de outra coisa em
    Contas a pagar (as pessoas de um lançamento): ver "Ajustes" da spec comprovantes-e-baixa.
    """

    __tablename__ = "connect_payable_items"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'entrevista' AND connect_interview_id IS NOT NULL "
            "AND connect_advance_id IS NULL) OR (kind = 'adiantamento' "
            "AND connect_advance_id IS NOT NULL AND connect_interview_id IS NULL)",
            name="ck_connect_payable_items_kind",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    # entrevista | adiantamento
    kind = Column(String(20), nullable=False, default="entrevista", server_default="entrevista")
    # uma linha por entrevista ou por adiantamento: a sincronização repetida não duplica
    connect_interview_id = Column(Integer, nullable=True, unique=True)
    connect_advance_id = Column(Integer, nullable=True, unique=True)
    project_ref_id = Column(
        Integer, ForeignKey("project_refs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    connect_interviewer_id = Column(Integer, nullable=False, index=True)
    # a parte do Financeiro: o valor da entrevista menos o que o adiantamento já pagou
    # (`amount − advanceCovered` do Connect), a pagar ou já pago por baixa
    amount = Column(Numeric(10, 2), nullable=False)
    launchedAt = Column(DateTime(timezone=True), nullable=False)
    dueOn = Column(Date, nullable=False)
    # a_pagar → pago; adiantamento se o adiantamento já pagou inteira (não se paga);
    # cancelado se o Connect apagou o lançamento
    status = Column(String(20), nullable=False, default="a_pagar", index=True)
    paidOn = Column(Date, nullable=True)
    # evento mais velho que o já aplicado é ignorado
    connectUpdatedAt = Column(DateTime(timezone=True), nullable=False)
    # Conferência do Connect (reunião de 03/12): o valor e o vencimento que o financeiro aprovou,
    # quando e quem. Só entra na conta "Do Connect" o item aprovado com o valor e o vencimento de
    # agora: o que mudou no Connect depois volta a esperar (services/connect_payroll.approved).
    # Sem quem aprovou: o item que já estava numa conta antes da conferência (e3f5a7c9b1d4)
    approved_amount = Column(Numeric(10, 2), nullable=True)
    approved_due = Column(Date, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    approved_by_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    syncedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
