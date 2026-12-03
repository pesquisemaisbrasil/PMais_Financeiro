from sqlalchemy import Column, Date, DateTime, Integer, Numeric, String, func

from db.connection import Base


class ProjectRef(Base):
    """Espelho mínimo do projeto do Connect (handoff/04). É a linha travada com
    `with_for_update()` quando se altera ou confirma um lote de comprovantes do projeto."""

    __tablename__ = "project_refs"

    id = Column(Integer, primary_key=True, index=True)
    # id no Connect, sem FK: a tabela está em outro banco
    connect_project_id = Column(Integer, nullable=False, unique=True)
    # só para listar sem chamar o Connect a cada tela; não é dado pessoal
    title = Column(String(255), nullable=False)
    # nulo = 30 dias
    paymentTermDays = Column(Integer, nullable=True)
    # O que o Connect manda do projeto (contrato 4.1 e 4.1.1), só para mostrar: no Financeiro esses
    # campos não se editam (ADR 0031, 02/12). O cliente é a empresa contratante, não dado pessoal.
    code = Column(String(30), nullable=True)
    roc = Column(String(30), nullable=True)
    # active | finished...; finished vira "encerrado" no projeto de Cadastros
    status = Column(String(20), nullable=True)
    # pesquisemais | ihea
    company = Column(String(20), nullable=True)
    clientCode = Column(String(10), nullable=True)
    clientName = Column(String(120), nullable=True)
    startDate = Column(Date, nullable=True)
    finishDate = Column(Date, nullable=True)
    valuePerInterview = Column(Numeric(12, 2), nullable=True)
    # nulo = sem limite (ADR 0005)
    budget = Column(Numeric(14, 2), nullable=True)
    # o `updatedAt` do projeto no Connect: a busca periódica continua daí (`updatedSince`)
    connectUpdatedAt = Column(DateTime(timezone=True), nullable=True)
    syncedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
