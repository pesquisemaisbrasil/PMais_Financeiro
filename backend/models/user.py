from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text, false, func

from db.connection import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    # sempre em minúsculas (services/auth.py: normalize_email)
    email = Column(String, unique=True, index=True, nullable=False)
    passwordHash = Column(String, nullable=False)
    # senha inicial de primeiro acesso (scripts/create_user.py --primeiro-acesso): a pessoa troca
    # por uma só dela antes do autenticador, e nada abre antes disso (spec acesso-e-auditoria)
    mustChangePassword = Column(Boolean, nullable=False, default=False, server_default=false())
    # financeiro (usuário) | admin | superadmin (core/permissions.py)
    role = Column(String(20), nullable=False, default="financeiro")
    # as telas que o admin bloqueou para a pessoa, separadas por vírgula (core/permissions.SCREENS)
    blockedScreensText = Column(
        "blockedScreens", String(300), nullable=False, default="", server_default=""
    )
    # as empresas que a pessoa vê, separadas por vírgula; nulo = todas (core/company_scope)
    companyAccessText = Column("companyAccess", String(1000), nullable=True)
    # os passeios já vistos (ProductTour), separados por vírgula: "geral" e o endereço da tela;
    # "*" é todos (quem já usava o sistema em 09/12/2026). Quem é cadastrado começa sem nenhum.
    toursSeenText = Column("toursSeen", Text, nullable=False, default="", server_default="")
    # active | inactive
    status = Column(String(20), nullable=False, default="active", index=True)
    # AES-256-GCM (core/crypto.py), nunca em claro. Já existe durante o cadastro, mas o
    # MFA só vale depois de mfaEnabledAt.
    totpSecretEncrypted = Column(String, nullable=True)
    mfaEnabledAt = Column(DateTime(timezone=True), nullable=True)
    # janela de 30 s do último código aceito: o mesmo código não vale duas vezes
    totpLastUsedStep = Column(Integer, nullable=True)
    mfaFailedAttempts = Column(Integer, nullable=False, default=0, server_default="0")
    mfaLockedUntil = Column(DateTime(timezone=True), nullable=True)
    lastSignedInAt = Column(DateTime(timezone=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    @property
    def mfaEnabled(self) -> bool:
        return self.mfaEnabledAt is not None

    @property
    def companyIds(self) -> list[int] | None:
        """As empresas liberadas; None é todas (o super admin sempre vê todas)."""
        if self.role == "superadmin" or self.companyAccessText is None:
            return None
        return [int(part) for part in self.companyAccessText.split(",") if part]

    @property
    def blockedScreens(self) -> list[str]:
        return [screen for screen in (self.blockedScreensText or "").split(",") if screen]

    @property
    def toursSeen(self) -> list[str]:
        return [tour for tour in (self.toursSeenText or "").split(",") if tour]
