from sqlalchemy import BigInteger, Column, DateTime, Integer, String, func

from db.connection import Base


class InboundEvent(Base):
    """Aviso de evento do Connect (fase 2 da integração), chegado pelo webhook ou pelo feed.

    Guardado uma vez por `eventId`: a entrega é "pelo menos uma vez" e o mesmo evento vem pelos
    dois caminhos. O aviso só diz o que reler; guarda o tipo e o projeto (ou o pedido de baixa) a
    reler, nunca o resto do `data` (valores, nomes). A exceção é o `interviewer.pix_changed`, que
    guarda o id da pessoa no Connect para achar as contas dela (fase 3). Apagado 35 dias depois
    de tratado.
    """

    __tablename__ = "inbound_events"

    id = Column(Integer, primary_key=True, index=True)
    eventId = Column(String(64), nullable=False, unique=True)
    seq = Column(BigInteger, nullable=False, index=True)
    type = Column(String(60), nullable=False)
    version = Column(Integer, nullable=False)
    occurredAt = Column(DateTime(timezone=True), nullable=False)
    # o que reler: o projeto do Connect ou, na baixa, o `paymentRef`
    connect_project_id = Column(Integer, nullable=True)
    paymentRef = Column(String(64), nullable=True)
    # só no `interviewer.pix_changed` (fase 3): a pessoa que trocou a chave, para marcar as contas
    # Do Connect dela que já tiveram planilha. Id do Connect, sem nome nem chave
    connect_interviewer_id = Column(Integer, nullable=True)
    # webhook | feed: por onde chegou primeiro
    source = Column(String(10), nullable=False)
    receivedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    # nulo = esperando a rodada; feito (releu) | ignorado (nada a reler nesta fase)
    processedAt = Column(DateTime(timezone=True), nullable=True, index=True)
    outcome = Column(String(20), nullable=True)


class ConnectFeedCursor(Base):
    """Até onde o feed `GET /events` já foi lido (o maior `seq`). Uma linha só. Fica à parte dos
    eventos: o que chegou pelo webhook não prova que o feed leu os anteriores."""

    __tablename__ = "connect_feed_cursor"

    id = Column(Integer, primary_key=True)
    seq = Column(BigInteger, nullable=False, default=0)
    readAt = Column(DateTime(timezone=True), nullable=True)
