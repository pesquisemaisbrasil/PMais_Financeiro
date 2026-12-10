"""Seed dos testes de tela (e2e, Playwright): banco SQLite descartável.

Apaga e recria `backend/e2e.db` com contas FICTÍCIAS. Quem roda é o
`frontend/playwright.config.ts`, antes de subir o uvicorn; os mesmos valores estão em
`frontend/e2e/fixtures.ts`. Cada teste usa a própria conta, porque um código aceito não vale
de novo e o estado de uma conta não pode vazar para outro teste.

Por segurança só aceita DATABASE_URL de SQLite em arquivo chamado e2e.db: nunca apaga um banco
de verdade.
"""

import os
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(BACKEND_DIR / 'e2e.db').as_posix()}")

_url = os.environ["DATABASE_URL"]
if not (_url.startswith("sqlite:///") and _url.endswith("e2e.db")):
    raise SystemExit("seed_e2e só roda com DATABASE_URL=sqlite:///.../e2e.db")
_target = Path(_url.removeprefix("sqlite:///"))
if not _target.is_absolute():
    _target = Path.cwd() / _target
if _target.exists():
    _target.unlink()

sys.path.append(str(BACKEND_DIR))

from core.crypto import encrypt_payload  # noqa: E402
from core.security import hash_password, hash_token  # noqa: E402
from db.connection import Base, SessionLocal, engine  # noqa: E402
from models.bank_reconciliation import (  # noqa: E402,F401
    BankReconciliation,
    BankReconciliationEvent,
)
from models.bank_statement import BankStatement, BankTransaction  # noqa: E402,F401
from models.connect_event import ConnectFeedCursor, InboundEvent  # noqa: E402,F401
from models.connect_payable_item import ConnectPayableItem  # noqa: E402
from models.connect_reconciliation import ConnectReconciliationDiff  # noqa: E402,F401
from models.demand import Demand  # noqa: E402,F401
from models.login_event import LoginEvent  # noqa: E402,F401
from models.mfa_recovery_code import MfaRecoveryCode  # noqa: E402
from models.notification import Notification  # noqa: E402,F401
from models.payable import Payable, PayableItem, PayablePayment  # noqa: E402
from models.period_closing import PeriodClosing, PeriodClosingEvent  # noqa: E402,F401
from models.project_ref import ProjectRef  # noqa: E402
from models.receipt import (  # noqa: E402,F401
    PaymentReceipt,
    PaymentRequest,
    PaymentReversal,
    ReceiptAllocation,
    ReceiptBatch,
)
from models.receivable import Receivable, ReceivableAdjustment  # noqa: E402
from models.reference import (  # noqa: E402
    BankAccount,
    BusinessUnit,
    Company,
    CostCenter,
    Customer,
    ExpenseCategory,
    PaymentMethod,
    Project,
    Supplier,
    TaxRate,
)
from models.refresh_token import RefreshToken  # noqa: E402,F401
from models.trusted_browser import TrustedBrowser  # noqa: E402,F401
from models.user import User  # noqa: E402
from scripts.seed_demo import seed as seed_payables  # noqa: E402
from services.payable import today  # noqa: E402

PASSWORD = "E2e!Fictic1a"
TOTP_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # gitleaks:allow
RECOVERY_CODE = "E2E2RECUPERACAO2"

WITHOUT_MFA = ["novo@e2e.invalid"]
# senha inicial de primeiro acesso (frontend/e2e/login.spec.ts): troca a senha antes do autenticador
FIRST_ACCESS = ["primeiro-acesso@e2e.invalid"]
# senha redefinida (make redefinir-senha): com o autenticador, troca a provisória antes do código
PASSWORD_RESET = ["senha-redefinida@e2e.invalid"]
WITH_MFA = [
    "ana@e2e.invalid",
    # desfazer baixa pelo Connect (frontend/e2e/desfazer-baixa.spec.ts): o admin e quem não é
    "desfazer-admin@e2e.invalid",
    "desfazer-usuario@e2e.invalid",
    *PASSWORD_RESET,
    "repete@e2e.invalid",
    "recupera@e2e.invalid",
    "roubo@e2e.invalid",
    "contas@e2e.invalid",
    # a seleção da lista não some depois de "Limpar filtros" (contas-a-pagar.spec.ts, 25/11)
    "selecao@e2e.invalid",
    "comprovantes@e2e.invalid",
    # a planilha de pagamento da conta Do Connect (planilha-de-pagamento.spec.ts, fase 3)
    "planilha@e2e.invalid",
    # recuperar a senha (recuperar-senha.spec.ts, 06/12): quem esqueceu e o admin que redefine
    "esqueceu@e2e.invalid",
    "senha-admin@e2e.invalid",
    # cadastrar pessoas e mudar o nível (cadastrar-pessoas.spec.ts, 07/12): só o super admin
    "cadastro-super@e2e.invalid",
    "cadastro-admin@e2e.invalid",
    "recorrencia@e2e.invalid",
    "receber@e2e.invalid",
    "receber2@e2e.invalid",
    "receber3@e2e.invalid",
    "importacao@e2e.invalid",
    "ajustes@e2e.invalid",
    "ajustes-receber@e2e.invalid",
    "cadastros@e2e.invalid",
    "repetir-detalhe@e2e.invalid",
    "cnpj@e2e.invalid",
    "relatorio@e2e.invalid",
    "passeio@e2e.invalid",
    "passeio-telas@e2e.invalid",
    "mascara@e2e.invalid",
    "unidade@e2e.invalid",
    "relatorio-antigo@e2e.invalid",
    "menu@e2e.invalid",
    "faixa@e2e.invalid",
    "agenda@e2e.invalid",
    "diautil@e2e.invalid",
    "extrato@e2e.invalid",
    "conciliacao@e2e.invalid",
    "divergencias@e2e.invalid",
    # a diferença da conferência diária em Divergências (fase 2, 03/12): outra conta, porque o
    # código do autenticador não vale duas vezes na mesma janela de 30 s
    "conferencia@e2e.invalid",
    "projetos-connect@e2e.invalid",
    # o filtro de origem no relatório do projeto (frontend/e2e/projetos-do-connect.spec.ts, 02/12)
    "relatorio-origem@e2e.invalid",
    "fechamento@e2e.invalid",
    "paginacao@e2e.invalid",
    "contas-erro@e2e.invalid",
    # a resposta atrasada de um filtro anterior não troca a lista da conferência (25/11)
    "extrato-ordem@e2e.invalid",
    # fluxo de caixa (frontend/e2e/fluxo-de-caixa.spec.ts, PF-74)
    "fluxo@e2e.invalid",
    # DRE (frontend/e2e/dre.spec.ts, PF-76)
    "dre@e2e.invalid",
    # fluxo mensal, recebimentos × ano e favoritos (frontend/e2e/relatorios-fase-2.spec.ts, PF-76)
    "fluxo-mensal@e2e.invalid",
    "recebimentos@e2e.invalid",
    "favoritos@e2e.invalid",
    # resultado por projeto (frontend/e2e/relatorios-fase-2.spec.ts, 10/12)
    "resultado@e2e.invalid",
    # Notas e RPA (frontend/e2e/notas-e-rpa.spec.ts, PF-60)
    "notas@e2e.invalid",
    # empresa preferida e o F5 que não volta para hoje (frontend/e2e/reuniao-26-11.spec.ts)
    "empresa@e2e.invalid",
    # baixa de incentivos pelos comprovantes (frontend/e2e/baixa-pelos-comprovantes.spec.ts)
    "baixa-incentivos@e2e.invalid",
    # testes com o financeiro de 16/11 (frontend/e2e/testes-16-11.spec.ts)
    "pedidos-projeto@e2e.invalid",
    "pedidos-lista@e2e.invalid",
    # acesso por empresa (frontend/e2e/acesso-por-empresa.spec.ts): o admin e quem ele limita
    "empresas-admin@e2e.invalid",
    "empresas-pessoa@e2e.invalid",
    # navegador liberado (frontend/e2e/navegador-liberado.spec.ts): a pessoa e o admin que libera
    "acessos@e2e.invalid",
    "acessos-admin@e2e.invalid",
    # campos obrigatórios, com conta própria: com o navegador liberado, cada conta usa um navegador
    "campos@e2e.invalid",
    # busca em todo o sistema (frontend/e2e/busca-geral.spec.ts)
    "busca@e2e.invalid",
    # carregar incentivos em lote (frontend/e2e/carregar-incentivos.spec.ts)
    "carregar-incentivos@e2e.invalid",
    # impostos retidos calculados na conta a receber nova (frontend/e2e/impostos-retidos.spec.ts)
    "impostos@e2e.invalid",
    # pedidos da reunião de 04/12 (frontend/e2e/reuniao-04-12.spec.ts): o rateio por projeto e
    # Todas; a empresa e a competência da conta a receber nova. Um por teste: o código do
    # autenticador não se repete
    "reuniao-04-12@e2e.invalid",
    "reuniao-04-12-receber@e2e.invalid",
    # Conferência do Connect (frontend/e2e/conferencia-do-connect.spec.ts): quem aprova e quem tem
    # a tela bloqueada
    "conferencia-connect@e2e.invalid",
    "conferencia-connect-bloqueada@e2e.invalid",
    # os três níveis de acesso e as demandas (frontend/e2e/niveis-de-acesso.spec.ts)
    "niveis-super@e2e.invalid",
    "niveis-admin@e2e.invalid",
    "niveis-usuario@e2e.invalid",
    # abas de telas, como no VS Code (frontend/e2e/abas.spec.ts)
    "abas@e2e.invalid",
]
# Só quem é administrador reabre um mês fechado e libera os navegadores.
ADMINS = [
    "fechamento@e2e.invalid",
    "desfazer-admin@e2e.invalid",
    "senha-admin@e2e.invalid",
    "cadastro-admin@e2e.invalid",
    "acessos-admin@e2e.invalid",
    "niveis-admin@e2e.invalid",
    "empresas-admin@e2e.invalid",
]
# passeio-telas anda pelos passeios de Acessos e Demandas, que só o super admin abre
SUPERADMINS = [
    "niveis-super@e2e.invalid",
    "cadastro-super@e2e.invalid",
    "passeio-telas@e2e.invalid",
]


def seed_receipts(db) -> None:  # type: ignore[no-untyped-def]
    """Projeto do Connect e duas entrevistas de R$ 20 da pessoa 87, que o Connect simulado
    (services/connect_gateway.py: SimulatedConnect) conhece pela chave do PDF do teste."""
    # O mesmo número do PRJ-1804 da conta do Connect: o envio de comprovantes abre nele (A18)
    project = ProjectRef(connect_project_id=1804, title="Pesquisa de mobilidade urbana")
    db.add(project)
    db.flush()
    for number in (1, 2):
        launched = datetime(2026, 1, number, tzinfo=UTC)
        db.add(
            ConnectPayableItem(
                connect_interview_id=5500 + number,
                project_ref_id=project.id,
                connect_interviewer_id=87,
                amount=Decimal("20.00"),
                launchedAt=launched,
                dueOn=date(2026, 2, number),
                connectUpdatedAt=launched,
            )
        )


def seed_connect_project(db) -> None:  # type: ignore[no-untyped-def]
    """Um projeto que veio do P+ Connect (ADR 0031) sem empresa (04/12), ainda sem cliente, unidade
    e centro de custo: o cadastro se completa no Financeiro, e a unidade escolhida dá a empresa."""
    db.add(
        ProjectRef(
            connect_project_id=2001,
            title="Estudo do Connect E2E",
            code="PRJ-2001",
            roc="9001",
            status="active",
            clientCode="CLX",
            clientName="Cliente Exemplo",
            startDate=date(2026, 11, 3),
            finishDate=date(2026, 12, 15),
            paymentTermDays=30,
            valuePerInterview=Decimal("40.00"),
            budget=Decimal("12000.00"),
        )
    )
    db.add(
        Project(
            code="2001",
            title="Estudo do Connect E2E",
            connect_project_id=2001,
        )
    )


def link_connect_people(db) -> None:  # type: ignore[no-untyped-def]
    """No lançamento do Connect, a Sandra é a pessoa 87 do Connect e fica com R$ 40, o valor dos
    dois Pix do PDF do teste; o Marcos passa para R$ 280, e o total do lançamento não muda."""
    sandra = db.query(PayableItem).filter(PayableItem.name.like("Sandra%")).one()
    marcos = db.query(PayableItem).filter(PayableItem.name.like("Marcos%")).one()
    sandra.amount, marcos.amount = Decimal("40.00"), Decimal("280.00")
    sandra.connect_interviewer_id = 87


def seed_payment_sheet(db) -> None:  # type: ignore[no-untyped-def]
    """Uma conta Do Connect em 2030 (longe dos totais de hoje) para a planilha de pagamento: a
    pessoa 87, que o Connect simulado conhece pela chave, e uma pessoa sem chave lá. R$ 321,45,
    para o teste achar a conta pela busca."""
    company = db.query(Company).filter_by(name="PPlus").one()
    unit = db.query(BusinessUnit).filter_by(company_id=company.id, name="Consumo SP").one()
    due = date(2030, 5, 10)
    db.add(
        Payable(
            company_id=company.id,
            unit_id=unit.id,
            cost_center_id=db.query(CostCenter).filter_by(name="Campo").one().id,
            category_id=db.query(ExpenseCategory).filter_by(code="2.01").one().id,
            payment_method_id=db.query(PaymentMethod).filter_by(name="Pix").one().id,
            origin="connect",
            importKey=f"connect:1804:{due.isoformat()}",
            payeeName="2 entrevistadores",
            description="Entrevistadores do Connect · planilha E2E",
            issueDate=date(2030, 5, 1),
            dueDate=due,
            competence="2030-05",
            amount=Decimal("321.45"),
            items=[
                PayableItem(
                    name="Maria Exemplo",
                    documentType="NF",
                    amount=Decimal("201.45"),
                    invoiceStatus="Pendente",
                    connect_interviewer_id=87,
                ),
                PayableItem(
                    name="Pessoa Sem Chave",
                    documentType="RPA",
                    amount=Decimal("120.00"),
                    connect_interviewer_id=95,
                ),
            ],
        )
    )


def seed_connect_review(db) -> None:  # type: ignore[no-untyped-def]
    """Um lançamento do Connect esperando a Conferência do Connect: o projeto 1810, pronto para a
    folha (unidade e centro de custo), com duas entrevistas da pessoa 87 e uma da 91, que o Connect
    simulado conhece pelo nome. Vence em 2030, longe dos totais de hoje. O plano de contas da folha
    (006.047) entra aqui; a forma é o "Pix" dos dados de demonstração. Quem tem a tela bloqueada
    não vê o menu."""
    company = db.query(Company).filter_by(name="PPlus").one()
    unit = db.query(BusinessUnit).filter_by(company_id=company.id, name="Consumo SP").one()
    db.add(ExpenseCategory(code="006.047", name="Ps_Entrevistador"))
    ref = ProjectRef(
        connect_project_id=1810, title="Pesquisa da conferência E2E", paymentTermDays=30
    )
    db.add(ref)
    db.add(
        Project(
            code="1810",
            title="Pesquisa da conferência E2E",
            company_id=company.id,
            connect_project_id=1810,
            unit_id=unit.id,
            cost_center_id=db.query(CostCenter).filter_by(name="Campo").one().id,
        )
    )
    db.flush()
    launched = datetime(2026, 12, 2, tzinfo=UTC)
    for interview, person, amount in (
        (7701, 87, "55.10"),
        (7702, 87, "55.10"),
        (7703, 91, "64.30"),
    ):
        db.add(
            ConnectPayableItem(
                connect_interview_id=interview,
                project_ref_id=ref.id,
                connect_interviewer_id=person,
                amount=Decimal(amount),
                launchedAt=launched,
                dueOn=date(2030, 7, 15),
                connectUpdatedAt=launched,
            )
        )
    blocked = db.query(User).filter(User.email == "conferencia-connect-bloqueada@e2e.invalid").one()
    blocked.blockedScreensText = "conferencia-connect"


def seed_undo_payment(db) -> None:  # type: ignore[no-untyped-def]
    """Uma conta Do Connect já paga por um Pix que o Connect aplicou (R$ 37,90, a pessoa 88 do
    projeto 1806), para desfazer a baixa. O Pix é de 2025, longe do mês que o teste de fechamento
    fecha; a conta vence em 2030, longe dos totais de hoje. Achada pelo valor."""
    user = db.query(User).filter(User.email == "desfazer-admin@e2e.invalid").one()
    company = db.query(Company).filter_by(name="PPlus").one()
    unit = db.query(BusinessUnit).filter_by(company_id=company.id, name="Consumo SP").one()
    method = db.query(PaymentMethod).filter_by(name="Pix").one()
    account = db.query(BankAccount).filter_by(name="Itaú · PPlus").one()
    project = ProjectRef(connect_project_id=1806, title="Pesquisa para desfazer baixa")
    db.add(project)
    db.flush()
    paid_on = date(2025, 6, 10)
    amount = Decimal("37.90")
    item = PayableItem(
        name="Paula Exemplo",
        documentType="RPA",
        amount=amount,
        connect_interviewer_id=88,
        paidOn=paid_on,
    )
    payable = Payable(
        company_id=company.id,
        unit_id=unit.id,
        cost_center_id=db.query(CostCenter).filter_by(name="Campo").one().id,
        category_id=db.query(ExpenseCategory).filter_by(code="2.01").one().id,
        payment_method_id=method.id,
        origin="connect",
        importKey="connect:1806:2030-06-14",
        payeeName="1 entrevistador",
        description="Entrevistadores do Connect · desfazer E2E",
        issueDate=date(2030, 6, 1),
        dueDate=date(2030, 6, 14),
        competence="2030-06",
        amount=amount,
        items=[item],
    )
    db.add(payable)
    db.flush()
    db.add(
        PayablePayment(
            payable_id=payable.id,
            paidOn=paid_on,
            amount=amount,
            bank_account_id=account.id,
            payment_method_id=method.id,
            transactionId="E2EDESFAZER0001",
            note="Pix lido do comprovante",
            created_by_user_id=user.id,
        )
    )
    interview = ConnectPayableItem(
        connect_interview_id=6601,
        project_ref_id=project.id,
        connect_interviewer_id=88,
        amount=amount,
        launchedAt=datetime(2025, 6, 2, tzinfo=UTC),
        dueOn=paid_on,
        connectUpdatedAt=datetime(2025, 6, 10, tzinfo=UTC),
        status="pago",
        paidOn=paid_on,
    )
    batch = ReceiptBatch(
        project_ref_id=project.id,
        payable_id=payable.id,
        uploaded_by_user_id=user.id,
        confirmed_by_user_id=user.id,
        status="confirmado",
        partsExpected=1,
        confirmedAt=datetime(2025, 6, 10, 15, tzinfo=UTC),
    )
    db.add_all([interview, batch])
    db.flush()
    receipt = PaymentReceipt(
        batch_id=batch.id,
        page=1,
        payeeKeyMasked="***88",
        amount=amount,
        paidOn=paid_on,
        e2eId="E2EDESFAZER0001",
        group="no_projeto",
        connect_interviewer_id=88,
        status="pago",
    )
    db.add(receipt)
    db.flush()
    db.add(ReceiptAllocation(receipt_id=receipt.id, payable_item_id=interview.id, amount=amount))
    db.add(
        PaymentRequest(
            receipt_id=receipt.id,
            paymentRef="fin-pay-e2e-desfazer",
            status="aplicada",
            attempts=1,
            sentAt=datetime(2025, 6, 10, 15, tzinfo=UTC),
            appliedAt=datetime(2025, 6, 10, 15, tzinfo=UTC),
        )
    )


def seed_reconciliation(db) -> None:  # type: ignore[no-untyped-def]
    """Uma conta já paga (R$ 450,00, em 02/04/2030) no Itaú · PPlus, para o teste de conciliação do
    extrato achar a sugestão. Em 2030, para não mexer nos totais dos outros testes."""
    user = db.query(User).filter(User.email == "conciliacao@e2e.invalid").one()
    company = db.query(Company).filter_by(name="PPlus").one()
    pix = db.query(PaymentMethod).filter_by(name="Pix").one()
    payable = Payable(
        company_id=company.id,
        unit_id=db.query(BusinessUnit).filter_by(company_id=company.id, name="Consumo SP").one().id,
        cost_center_id=db.query(CostCenter).filter_by(name="Administrativo").one().id,
        category_id=db.query(ExpenseCategory).filter_by(code="2.04").one().id,
        payment_method_id=pix.id,
        supplier_id=db.query(Supplier).filter_by(nickname="Ponto Certo").one().id,
        description="Conciliação E2E · material gráfico",
        documentType="NF",
        documentNumber="5521",
        documentDate=date(2030, 4, 1),
        issueDate=date(2030, 4, 1),
        dueDate=date(2030, 4, 2),
        competence="2030-04",
        amount=Decimal("450.00"),
        created_by_user_id=user.id,
    )
    db.add(payable)
    db.flush()
    db.add(
        PayablePayment(
            payable_id=payable.id,
            paidOn=date(2030, 4, 2),
            amount=Decimal("450.00"),
            bank_account_id=db.query(BankAccount).filter_by(name="Itaú · PPlus").one().id,
            payment_method_id=pix.id,
            note="Baixa do teste de conciliação",
            created_by_user_id=user.id,
        )
    )


def seed_receivables(db) -> None:  # type: ignore[no-untyped-def]
    """Dois clientes e três títulos fictícios: dois da Alfa vencidos (um com abatimento) e um da
    Beta a vencer. O plano de contas ganha a conta de receita que o Contas a receber usa."""
    revenue = ExpenseCategory(code="1.01", name="Receita de pesquisa", kind="receita")
    alfa = Customer(nickname="Alfa", name="Alfa Pesquisas Ltda", document="11222333000181")
    beta = Customer(nickname="Beta", name="Beta Consultoria")
    db.add_all([revenue, alfa, beta])
    db.flush()
    company = db.query(Company).filter_by(name="PPlus").one()
    unit = db.query(BusinessUnit).filter_by(name="Consumo SP").one()
    center = db.query(CostCenter).filter_by(name="Administrativo").one()
    project = db.query(Project).filter_by(code="1804").one()
    on = today()

    def title(customer, description, days, amount, withheld="0.00"):  # type: ignore[no-untyped-def]
        due = on + timedelta(days=days)
        adjustments = (
            [
                ReceivableAdjustment(
                    kind="imposto", description="Retenção na nota", amount=Decimal(withheld)
                )
            ]
            if Decimal(withheld) > 0
            else []
        )
        db.add(
            Receivable(
                customer_id=customer.id,
                project_id=project.id,
                company_id=company.id,
                unit_id=unit.id,
                cost_center_id=center.id,
                category_id=revenue.id,
                description=description,
                issueDate=on - timedelta(days=40),
                dueDate=due,
                competence=due.strftime("%Y-%m"),
                amount=Decimal(amount),
                adjustments=adjustments,
            )
        )

    title(alfa, "Satisfação · 1ª parcela", -10, "1000.00", "100.00")
    title(alfa, "Satisfação · 2ª parcela", -3, "500.00")
    title(beta, "Tracking mensal", 10, "700.00")


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        password_hash = hash_password(PASSWORD)
        for email in WITHOUT_MFA + WITH_MFA + FIRST_ACCESS:
            db.add(
                User(
                    name=email.split("@")[0],
                    email=email,
                    passwordHash=password_hash,
                    mustChangePassword=email in FIRST_ACCESS + PASSWORD_RESET,
                )
            )
        db.commit()
        for email in WITH_MFA:
            user = db.query(User).filter(User.email == email).one()
            user.totpSecretEncrypted = encrypt_payload(
                TOTP_SECRET, f"users:totpSecretEncrypted:{user.id}"
            )
            user.mfaEnabledAt = datetime.now(UTC)
            if email in ADMINS:
                user.role = "admin"
            if email in SUPERADMINS:
                user.role = "superadmin"
            if email == "passeio-telas@e2e.invalid":
                # quem já usava o sistema (a migração de 09/12 marca "*"): nada abre sozinho
                user.toursSeenText = "*"
            db.add(MfaRecoveryCode(user_id=user.id, codeHash=hash_token(RECOVERY_CODE)))
        seed_payables(db)
        seed_receipts(db)
        seed_connect_project(db)
        link_connect_people(db)
        seed_receivables(db)
        seed_reconciliation(db)
        seed_payment_sheet(db)
        seed_undo_payment(db)
        seed_connect_review(db)
        # Impostos retidos zerados: os testes que lançam conta conferem valores exatos. O teste
        # e2e/impostos-retidos.spec.ts liga os percentuais e volta a zerar no fim.
        for code in ("pis", "cofins", "csll", "ir"):
            db.add(TaxRate(code=code, rate=Decimal("0")))
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    main()
