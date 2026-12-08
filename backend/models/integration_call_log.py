from sqlalchemy import Column, DateTime, Integer, String, func

from db.connection import Base


class IntegrationCallLog(Base):
    """Uma chamada da integração com o P+ Connect (fase 5): cada ida do Financeiro ao Connect
    (`saida`, uma linha por tentativa) e cada aviso do Connect no webhook (`entrada`).

    Serve para acompanhar a integração na virada e depois dela (quantas chamadas, quanto demoram,
    quais falharam) e para achar a mesma chamada no log do Connect pelo `requestId`. Nunca guarda
    corpo, parâmetros, token nem cabeçalho; a rota fica no modelo, sem ids (`/payments/{id}`).
    Apagada 90 dias depois (`services/integration_calls.py`).
    """

    __tablename__ = "integration_call_logs"

    id = Column(Integer, primary_key=True)
    # saida (Financeiro → Connect) | entrada (webhook do Connect)
    direction = Column(String(10), nullable=False)
    method = Column(String(10), nullable=False)
    route = Column(String(120), nullable=False)
    # HTTP da resposta; nulo quando ela não veio (ver `failure`)
    status = Column(Integer, nullable=True)
    # só sem resposta: sem_conexao | tempo_esgotado | erro_de_rede
    failure = Column(String(20), nullable=True)
    durationMs = Column(Integer, nullable=False)
    # na saída, o X-Request-Id (o Connect grava o mesmo no log dele); na entrada, o eventId do aviso
    requestId = Column(String(64), nullable=True)
    # na saída, a tentativa da mesma chamada (1, 2, 3); na entrada, sempre 1
    attempt = Column(Integer, nullable=False, default=1)
    createdAt = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
