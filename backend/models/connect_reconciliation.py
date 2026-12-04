from sqlalchemy import Column, Date, DateTime, ForeignKey, Index, Integer, String, func, text

from db.connection import Base


class ConnectReconciliationDiff(Base):
    """Diferença da conferência diária entre o espelho e o Connect (fase 2 da integração). Aparece
    em Divergências para uma pessoa olhar: nada é corrigido sozinho. Só números e situações, sem
    nome nem chave. Enquanto está aberta, a conferência do dia seguinte atualiza a mesma linha."""

    __tablename__ = "connect_reconciliation_diffs"
    __table_args__ = (
        # uma aberta por projeto: duas instâncias da API conferindo juntas não duplicam
        Index(
            "uq_connect_reconciliation_diffs_open",
            "project_ref_id",
            unique=True,
            postgresql_where=text('"resolvedAt" IS NULL'),
            sqlite_where=text('"resolvedAt" IS NULL'),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    project_ref_id = Column(
        Integer, ForeignKey("project_refs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    firstSeenOn = Column(Date, nullable=False)
    lastSeenOn = Column(Date, nullable=False)
    message = Column(String(500), nullable=False)
    resolvedAt = Column(DateTime(timezone=True), nullable=True)
    resolved_by_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    resolutionNote = Column(String(500), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
