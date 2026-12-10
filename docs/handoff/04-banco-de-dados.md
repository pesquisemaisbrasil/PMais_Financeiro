# Banco de dados

Como montar e evoluir o Postgres do Financeiro: database e roles separados, convenções, tipos, migrations, dado pessoal, auditoria e o **modelo de dados proposto**, derivado das tabelas financeiras que hoje vivem no P+ Connect (`backend/models/payment_receipt.py`, `interview.py`, `export_log.py`, `pii_access_log.py`, `budget_change_log.py`).

## Postgres separado

Decisão do PO: outro **database** com **usuário próprio**. Mesmo servidor é aceito (dev, homologação); em produção, de preferência servidor separado. O Financeiro **nunca** recebe usuário, senha ou rota de rede para o database do Connect.

Duas roles:

| Role | Para quê | Privilégios |
|---|---|---|
| `financeiro_migrator` | dona das tabelas; só o `alembic upgrade` usa | dona do database e do schema |
| `financeiro_app` | a API e os scripts | `SELECT, INSERT, UPDATE, DELETE` nas tabelas; `USAGE` nas sequências; **sem** `UPDATE/DELETE` nas tabelas de auditoria |

Nenhuma das duas é superuser. O Connect hoje usa uma role só (`postgres` no compose) e não tem role de migração: isto é **novo** no Financeiro. Se for usar só uma role no começo, que seja uma role dedicada, não `postgres`.

```sql
-- como superuser, uma vez por ambiente (senhas vêm do cofre, nunca do repo)
CREATE ROLE financeiro_migrator LOGIN PASSWORD '<do-cofre>'
  NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE financeiro_app LOGIN PASSWORD '<do-cofre>'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;

CREATE DATABASE financeiro OWNER financeiro_migrator;
REVOKE ALL ON DATABASE financeiro FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE financeiro TO financeiro_app;

\c financeiro
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO financeiro_migrator;
GRANT USAGE ON SCHEMA public TO financeiro_app;

-- tudo que o migrator criar daqui pra frente já nasce liberado para a app
ALTER DEFAULT PRIVILEGES FOR ROLE financeiro_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO financeiro_app;
ALTER DEFAULT PRIVILEGES FOR ROLE financeiro_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO financeiro_app;

-- no MESMO servidor do Connect: garanta que ninguém do Financeiro entra lá
REVOKE CONNECT ON DATABASE entrevistadores_connect FROM PUBLIC;
```

Auditoria append-only, numa migration logo depois de criar a tabela (role da app vem de variável, não fixa no código):

```sql
REVOKE UPDATE, DELETE ON pii_access_logs, export_logs FROM financeiro_app;
```

O `integration_call_logs` fica de fora: é registro operacional, e a aplicação apaga as linhas antigas (Ajuste de 07/12 em [acesso-e-auditoria](../specs/acesso-e-auditoria.md)).

O mesmo vale para as baixas e o histórico das contas: `payable_payments`, `payable_events` (migration `9947141b77e5`), `receivable_payments` e `receivable_events` (migration `f6c8e0a2b4d6`), `record_events` (`e63f9c4a2b31`) e as tabelas de anexos. O CI confere, com a role da app, que apagar ou alterar essas linhas é recusado. Desde 03/12/2026 (migration `c2e4a6b8d0f1`), `payable_events.user_id` pode ser nulo: é o que a folha do Connect faz sozinha (lançou, mudou, cancelou), e a tela mostra "P+ Connect" como autor. O downgrade falha se já houver linha sem usuário, de propósito: inventar um autor seria falso.

No `alembic/env.py`, leia `MIGRATION_DATABASE_URL` (se existir) em vez de `DATABASE_URL`. No Connect o `env.py` usa só `DATABASE_URL`:

```python
from core.config import DATABASE_URL
config.set_main_option("sqlalchemy.url", DATABASE_URL)
```

Complete no `pg_hba.conf`: `financeiro_*` só entra no database `financeiro`, só pela rede da API, com `scram-sha-256`.

## Convenções de tabela, coluna, índice e FK

| Item | Regra | Exemplo real do Connect |
|---|---|---|
| Tabela | snake_case, plural | `receipt_batches` |
| PK | `id = Column(Integer, primary_key=True, index=True)` | todas |
| Coluna de dado | camelCase | `partsExpected`, `payeeKeyMasked`, `confirmedAt` |
| FK | snake_case `*_id`, `index=True`, **`ondelete` sempre explícito** | `batch_id = Column(Integer, ForeignKey("receipt_batches.id", ondelete="CASCADE"), nullable=False, index=True)` |
| Índice | `op.f('ix_<tabela>_<coluna>')` nas migrations | `ix_payment_receipts_e2eId` |
| Único composto | `UniqueConstraint` em `__table_args__` | `UniqueConstraint("batch_id", "partIndex")` |
| Único por estado | índice parcial com nome `uq_<tabela>_<o_que>` | `uq_payment_receipts_e2e_paid` |
| Status | `String(20)` com valores pt-BR e comentário listando a máquina de estados | `# enviando → pronto (todas as partes lidas) → confirmado` |
| Docstring do model | explica **por quê** (minimização, idempotência, retenção) | `PaymentReceipt`, `ExportLog` |

`ondelete` por tipo de relação:

| Relação | `ondelete` | Exemplo real |
|---|---|---|
| Filho que não existe sem o pai | `CASCADE` | `receipt_batch_parts.batch_id` |
| Quem fez algo, registro deve sobreviver | `SET NULL` (coluna `nullable=True`) | `receipt_batches.uploaded_by_user_id`, `budget_change_logs.changed_by_user_id` |
| Auditoria ou prova de pagamento | **`RESTRICT`** | `export_logs.user_id`, `pii_access_logs.accessed_by_user_id`, `interviews.interviewer_id` |

Nunca apague em cascata o que prova pagamento. No Connect, `tests/test_fk_ondelete.py` testa o comportamento de FKs importantes (cascata, `SET NULL`, `RESTRICT`); **não existe** um teste que percorre todas as FKs. No Financeiro, crie esse teste genérico:

```python
def test_every_fk_declares_ondelete() -> None:
    for table in Base.metadata.sorted_tables:
        for fk in table.foreign_keys:
            assert fk.ondelete, f"{table.name}.{fk.parent.name} sem ondelete"
```

ID do Connect guardado no Financeiro é **coluna inteira sem FK** (`connect_interview_id`), porque a tabela está em outro banco. Nome sempre com prefixo `connect_`.

## Tipos

| Dado | Tipo | Observação |
|---|---|---|
| Dinheiro por item | `Numeric(10, 2)` | `payment_receipts.amount`, `interviews.earnedValue` |
| Totais/orçamento | `Numeric(12, 2)` | `projects.budget`, `budget_change_logs.oldBudget` |
| Instante | `DateTime(timezone=True)`, `server_default=func.now()` | `createdAt`; `updatedAt` com `onupdate=func.now()` |
| Data de calendário | `Date` | `paidOn`, `paidAt` |
| Lista/estrutura pequena | `JSON` (`sqlalchemy.types.JSON`) | `export_logs.filters`, `pii_access_logs.fields` |
| Texto com teto | `String(n)` | `status String(20)`, `error String(255)`, `e2eId String(64)` |
| Hash HMAC-SHA256 | `String(64)` | `payeeKeyHash` |
| Cifrado (AES-GCM base64) | `String` sem limite | `payeeNameEncrypted`, `pixKeyEncrypted` |
| Booleano | `Boolean, nullable=False, default=False, server_default="false"` | `users.canEditBudget` |

Enum: o Connect usa `Enum(..., name="role_enum")` em colunas antigas (`users.role`, `interviews.status`) e `String(20)` nas novas. Para o Financeiro, prefira `String` + comentário: alterar enum do Postgres em migration é trabalhoso.

## Migrations (Alembic)

- Um arquivo por mudança em `alembic/versions/`, docstring em pt-BR, `upgrade()` e **`downgrade()` funcional**.
- **Uma head só.** Duas branches criaram migration ao mesmo tempo: faça `alembic merge` ou rebase do `down_revision` antes do PR.
- Toda tabela nova: import do model em `alembic/env.py` (senão o autogenerate e o `alembic check` não a veem):

```python
from models.payment_receipt import (  # noqa: F401 (registers model on Base.metadata)
    PaymentReceipt,
    ReceiptBatch,
    ReceiptBatchPart,
)
```

- O container roda `alembic upgrade head` ao subir: migration quebrada = API fora. Backup antes de subir versão com migration.
- Índice parcial real (`e5f6a7b8c9d0_receipt_e2e_unique_only_when_paid.py`):

```python
def upgrade() -> None:
    """Upgrade schema."""
    # Envio só conferido (sem baixa) não pode travar o mesmo PDF em outro envio.
    op.drop_constraint('payment_receipts_e2eId_key', 'payment_receipts', type_='unique')
    op.create_index(op.f('ix_payment_receipts_e2eId'), 'payment_receipts', ['e2eId'], unique=False)
    op.create_index(
        'uq_payment_receipts_e2e_paid', 'payment_receipts', ['e2eId'],
        unique=True, postgresql_where=sa.text("status = 'pago'"),
    )

def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_payment_receipts_e2e_paid', table_name='payment_receipts')
    op.drop_index(op.f('ix_payment_receipts_e2eId'), table_name='payment_receipts')
    op.create_unique_constraint('payment_receipts_e2eId_key', 'payment_receipts', ['e2eId'])
```

No model, o mesmo índice declara `postgresql_where` **e** `sqlite_where` (os testes rodam em SQLite):

```python
__table_args__ = (
    Index("uq_payment_receipts_e2e_paid", "e2eId", unique=True,
          postgresql_where=text("status = 'pago'"), sqlite_where=text("status = 'pago'")),
)
```

### Migration no CI

Os testes rodam em SQLite em memória com o schema criado pelos models; por isso existe um job separado com **Postgres 16 real** (`.github/workflows/tests.yml`, job `migrations`):

```yaml
services:
  postgres:
    image: postgres:16
    env: { POSTGRES_USER: postgres, POSTGRES_PASSWORD: postgres, POSTGRES_DB: financeiro }
    ports: ["5432:5432"]
    options: --health-cmd "pg_isready -U postgres" --health-interval 5s --health-retries 10
steps:
  - run: alembic upgrade head          # aplica tudo
  - run: alembic check                 # drift entre models e migrations
  - run: alembic downgrade -1          # downgrade da última funciona
  - run: alembic upgrade head          # e volta
```

Acrescente no Financeiro (não existe no Connect): `test "$(alembic heads | wc -l)" -eq 1` e, se usar as duas roles, rodar o `upgrade` com a role de migração e um teste rápido de `INSERT/SELECT` com a role da app.

## Dado pessoal no banco

Copie `backend/core/security.py` e `backend/core/crypto.py` do Connect. Três técnicas, cada uma com uso certo:

| Técnica | Função | Quando | Exemplo |
|---|---|---|---|
| HMAC-SHA256 com chave secreta (não reversível) | `hash_cpf`, `hash_pix` (`core/security.py`) | só precisa **comparar** | `users.cpfHash`, `payment_receipts.payeeKeyHash` |
| AES-256-GCM, nonce de 12 bytes, `base64(nonce + ciphertext)` | `encrypt_payload` / `decrypt_payload` (`core/crypto.py`) | precisa **ler de volta** | `payment_receipts.payeeNameEncrypted` |
| Máscara | `mask_pix_key` (`services/finance.py`) | precisa **mostrar sem expor** | `payeeKeyMasked`: `ful***@exemplo.com`, `123***09` |

```python
def hash_pix(pix_key: str) -> str:
    normalized = normalize_pix_key(pix_key)   # core/pix.py: e-mail minúsculo, CPF/CNPJ só dígitos, telefone +55…
    return hmac.new(PIX_SECRET_KEY.encode(), normalized.encode(), hashlib.sha256).hexdigest()

def encrypt_payload(plaintext: str) -> str:
    nonce = os.urandom(12)
    return base64.b64encode(nonce + _get_aesgcm().encrypt(nonce, plaintext.encode(), None)).decode()
```

Regras no Financeiro:

- **CPF**: só hash (ADR 0003 do Connect). Nem coluna cifrada.
- **Chave Pix do entrevistador**: **não é guardada**. Vem da rota auditada do Connect, em memória, na hora de montar a planilha.
- **Chave Pix lida do comprovante**: só `payeeKeyHash` + `payeeKeyMasked` (como hoje).
- **Nome do recebedor do comprovante**: cifrado, mostrado só quando a chave não casa com ninguém.
- **Nunca** texto bruto do PDF, CPF do recebedor ou dados da conta pagadora.
- Trocar `PIX_SECRET_KEY` ou `ENCRYPTION_KEY` depois de ter dado quebra hashes e cifras: as chaves são para sempre (ou exigem script de rotação).
- Mudou o que se guarda: atualize o inventário de dados e o ROPA no mesmo PR.

### Arquivos (MinIO, duas camadas)

Hoje o Connect **não** guarda o PDF de comprovante (ADR 0002) e **não** usa SSE nem KES no MinIO: o bucket é privado e a leitura é por URL pré-assinada de 5 minutos (`core/storage.py`). No Financeiro, se um arquivo for guardado (decisão de retenção do DPO pendente):

1. **Envelope no backend**: gera uma chave de dados aleatória de 32 bytes por arquivo, cifra o conteúdo com AES-256-GCM, e guarda essa chave **cifrada** com `encrypt_payload` (chave mestra `ENCRYPTION_KEY`) na tabela `stored_files`.
2. **SSE no MinIO via KES**: `put_object(..., ServerSideEncryption="aws:kms", SSEKMSKeyId=MINIO_SSE_KMS_KEY_ID)`.
3. Download passa pela API (decifra e devolve), nunca URL pré-assinada direta, porque o objeto no bucket está cifrado pelo backend.

**Hoje (06/11/2026, anexos das contas a pagar):** só a camada 1 existe, com a chave-mestra própria `FILES_MASTER_KEY` no lugar da `ENCRYPTION_KEY`, e a tabela é `payable_attachments` (não `stored_files`). Ver o [ADR 0012](../architecture/adr/0012-anexos-das-contas-cifrados-por-arquivo.md).

## Tabelas de auditoria (append-only)

Padrão do Connect: tabela própria por tipo de evento, só `INSERT`, FK de quem agiu com `RESTRICT`, docstring dizendo o porquê.

```python
class PiiAccessLog(Base):
    """Registro append-only de quando um terceiro (admin) viu dado sensível
    decriptado de outro usuário. Não loga a própria pessoa vendo seus dados."""
    __tablename__ = "pii_access_logs"
    accessed_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    accessed_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    fields = Column(JSON, nullable=False)  # ex: ["pixKey", "sensitiveInfo"]
    accessedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

class ExportLog(Base):   # uma linha por exportação, não por pessoa exportada
    user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    export_type = Column(String, nullable=False, index=True)
    filters = Column(JSON, nullable=False)
    row_count = Column(Integer, nullable=False)

class BudgetChangeLog(Base):   # de/para de valor
    changed_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    oldBudget = Column(Numeric(12, 2), nullable=True)
    newBudget = Column(Numeric(12, 2), nullable=True)
```

A planilha de pagamentos do Connect grava **uma linha de `PiiAccessLog` por pessoa** cuja chave Pix completa saiu, mais **um `ExportLog`** da exportação (`services/payment_sheet.py`). No Connect, append-only é só convenção (não há `REVOKE` no banco); no Financeiro, reforce com o `REVOKE UPDATE, DELETE` acima.

## Modelo de dados proposto para o Financeiro

### O que fica onde

| Fica no **Connect** (fonte da verdade) | Vai para o **Financeiro** |
|---|---|
| `users`, `interviewer_profiles`: pessoa, CPF (hash), chave Pix (cifrada), WhatsApp | Usuários **do Financeiro** (equipe de pagamento, admin) |
| `projects`: título, `valuePerInterview`, `paymentTermDays`, `budget` | Espelho mínimo de projeto (id + título + prazo) só para trava e listagem |
| `interviews`: o que é devido (`earnedValue`, `createdAt`) | Espelho mínimo de "itens a pagar" por `connect_interview_id` |
| Status "pago" da entrevista (`paidAt` + referência do pagamento) — gravado quando o Financeiro pede a baixa | `receipt_batches`, `receipt_batch_parts`, `payment_receipts`, alocação comprovante → item (a baixa) |
| `budget_change_logs`, orçamento como teto duro | Planilha de pagamentos, `export_logs` e `pii_access_logs` dela |
| Notificação ao entrevistador ("Pagamento de R$ …") e fila de WhatsApp | Outbox de eventos ao Connect, eventos recebidos, contas de serviço, idempotência |

Mudança necessária **no Connect** na migração: `interviews.payment_receipt_id` (FK para `payment_receipts`, que sai do Connect) vira uma referência externa sem FK (ex.: `financePaymentRef String(64)`), e as tabelas `receipt_*`/`payment_receipts` do Connect deixam de ser escritas. Isso é decisão a registrar nos dois repositórios.

### Tabelas

Convenção: colunas camelCase, FKs locais snake `*_id`, ids do Connect `connect_*_id` sem FK. Toda tabela tem `id` e `createdAt`.

**`users`**, **`refresh_tokens`**, **`password_reset_tokens`**: copie os models do Connect sem o `cpfHash` (login por e-mail, spec acesso-e-auditoria; `passwordHash` bcrypt, `role`, `status`). Papéis: `financeiro`, `admin`. Sem chave Pix, sem endereço, sem `encryptedPayload`.

**`sso_identities`** (PF-49): `user_id` (CASCADE), `provider` (`google`|`microsoft`), `subject` (Google: `sub`; Microsoft: `tid:oid`), único por `provider` + `subject`. Liga a conta ao identificador fixo da pessoa no provedor, no primeiro login por SSO.

**`project_refs`**: espelho mínimo de projeto.

| Coluna | Tipo | Motivo |
|---|---|---|
| `connect_project_id` | Integer, unique | id no Connect |
| `title` | String(255) | listar sem chamar o Connect a cada tela (não é dado pessoal) |
| `paymentTermDays` | Integer, nullable | prazo vigente (nulo = 30, `effective_payment_term`) |
| `syncedAt` | DateTime(tz) | quando foi atualizado pela última vez |

É a linha travada com `with_for_update()` na confirmação de lote (papel que `projects` tem hoje em `_lock_batch`).

**`payable_items`** (no código: **`connect_payable_items`**, porque `payable_items` já é das pessoas de um lançamento em Contas a pagar): espelho de entrevista e, desde 03/12/2026, de adiantamento a pagar (migration `d4f6b8a0c2e3`, fase 1 da integração). Sem nome nem chave Pix.

| Coluna | Tipo | Motivo |
|---|---|---|
| `kind` | String(20), padrão `entrevista` | `entrevista` ou `adiantamento`; um *check* exige exatamente um dos dois ids abaixo, o do tipo certo |
| `connect_interview_id` | Integer, **unique**, nullable | idempotência da sincronização; uma linha por entrevista |
| `connect_advance_id` | Integer, **unique**, nullable | o mesmo para o adiantamento (`GET /projects/{id}/advances`) |
| `project_ref_id` | FK `project_refs.id`, `RESTRICT` | não some com o projeto |
| `connect_interviewer_id` | Integer, index | id da ficha no Connect; casa com o comprovante |
| `amount` | Numeric(10,2) | a parte do Financeiro: `amount − advanceCovered` do Connect (o valor da entrevista menos o que o adiantamento já pagou), a pagar ou já pago por baixa. Desde 23/11/2026; antes, o `earnedValue` cheio |
| `launchedAt` | DateTime(tz) | `Interview.createdAt` (base do prazo) |
| `dueOn` | Date | `expected_payment_date` calculado no Connect |
| `status` | String(20) | `a_pagar → pago` (adiantamento: `to_pay` e `paid` do Connect); `adiantamento` se o adiantamento já pagou a entrevista inteira (`covered`, nunca vai para pagamento); `cancelado` se o Connect apagou o lançamento ou mandou um status desconhecido |
| `paidOn` | Date, nullable | data do Pix que pagou |
| `connectUpdatedAt` | DateTime(tz) | ignorar evento mais velho que o já aplicado |
| `syncedAt` | DateTime(tz) | |
| `approved_amount` | Numeric(10,2), nullable | valor aprovado na **Conferência do Connect** (08/12/2026, migration `e3f5a7c9b1d4`). O item entra na conta Do Connect só quando ele e `approved_due` batem com `amount` e `dueOn` (`connect_payroll.approved`); mudou no Connect, volta a esperar |
| `approved_due` | Date, nullable | vencimento aprovado |
| `approved_at` | DateTime(tz), nullable | quando foi aprovado; nulo = esperando a conferência |
| `approved_by_id` | FK `users.id`, `RESTRICT`, nullable | quem aprovou (o histórico da conta também diz). Nulo nos itens que a migration deu como aprovados por já estarem numa conta viva |

**`receipt_batches`**: igual ao Connect, trocando FKs de projeto e usuário.

| Coluna | Tipo | Motivo |
|---|---|---|
| `project_ref_id` | FK `project_refs.id`, `RESTRICT` | |
| `uploaded_by_user_id` / `confirmed_by_user_id` | FK `users.id`, `SET NULL` | lote sobrevive à conta |
| `status` | String(20) | `enviando → pronto → confirmado` |
| `partsExpected` | Integer | |
| `confirmedAt` | DateTime(tz), nullable | |
| `stored_file_id` | FK `stored_files.id`, `RESTRICT`, nullable | só se o DPO autorizar guardar o PDF |

**`receipt_batch_parts`**: igual ao Connect (`batch_id` CASCADE, `partIndex`, `pageOffset`, `receiptsCount`, `error String(255)`, `UniqueConstraint("batch_id", "partIndex")`).

**`payment_receipts`**: igual ao Connect.

| Coluna | Tipo | Motivo |
|---|---|---|
| `batch_id` | FK `receipt_batches.id`. **`RESTRICT`** (no Connect é CASCADE) | lote confirmado não pode levar a prova junto; cancelar lote não confirmado apaga os comprovantes no serviço, explicitamente |
| `page` | Integer | |
| `payeeNameEncrypted` | String | AES-GCM |
| `payeeKeyHash` | String(64), index | casar |
| `payeeKeyMasked` | String(255) | exibir |
| `amount` | Numeric(10,2) | |
| `paidOn` | Date | |
| `e2eId` | String(64), index + `uq_payment_receipts_e2e_paid` parcial (`status = 'pago'`) | nunca dar baixa duas vezes no mesmo Pix |
| `group` | String(30) | `no_projeto`, `fora_do_projeto`, `chave_nao_cadastrada`, `erro_leitura`, `duplicado` |
| `connect_interviewer_id` | Integer, nullable | quem casou (resposta do Connect) |
| `status` | String(20) | `pendente`, `pago`, `descartado`; desde a fase 4, `desfeito` (o Connect desfez a baixa casada errado: o ID do Pix fica livre) e `devolvido` (o banco devolveu o Pix: o ID continua usado) |
| `error` | String(255) | |

**`receipt_allocations`**: a baixa propriamente dita (no Connect são as colunas `payment_receipt_id`/`paidAt` em `interviews`).

| Coluna | Tipo | Motivo |
|---|---|---|
| `receipt_id` | FK `payment_receipts.id`, `RESTRICT` | prova |
| `payable_item_id` | FK `payable_items.id`, `RESTRICT`, **unique entre as que valem** (índice parcial `uq_receipt_allocations_item_active`, `reversedAt IS NULL`) | um item é pago uma vez só; depois de desfeita, pode ser pago de novo |
| `amount` | Numeric(10,2) | valor do item na hora (soma = valor do Pix, regra do valor exato) |
| `connectAckAt` | DateTime(tz), nullable | quando o Connect confirmou a baixa |
| `reversedAt` | DateTime(tz), nullable | quando o Connect desfez a baixa (fase 4); a linha fica como prova |

**`payable_items`** ganhou `connect_interviewer_id` (Integer, nulo, sem FK) e `paidOn` (Date, nulo): a pessoa do lançamento agrupado no Connect e o dia do Pix que a pagou.

**`payable_series`** (PF-57): `kind` (`mensal`|`semanal`|`parcelado`), `count`, `startDate`, `estimated`, `created_by_user_id` (SET NULL). `payables.series_id` (RESTRICT, nulo em conta avulsa) e `payables.seriesIndex` ligam cada ocorrência à série.

**`receivables.unit_id`** (migration `c3e5a7b9d1f3`, 16/11/2026): passou a aceitar nulo, porque nem toda empresa tem unidade (a FK continua `ondelete=RESTRICT`). A migration de volta recusa se houver título sem unidade: ela não inventa uma. **`payables.unit_id` continua obrigatório** (a Nova conta a pagar é como a do sistema antigo: a empresa vem da unidade).

**`payables.importKey`** (String(64), nulo, **índice único** `uq_payables_import_key`; migration `d5f7b9e1a3c4`, 16/11/2026): o HMAC da linha do relatório do sistema antigo (origem `relatorio`; o `origin` de contas importadas desse relatório). Reenviar o relatório só cria as contas cuja chave ainda não existe, e dois pedidos ao mesmo tempo não criam a mesma conta (a unicidade barra o segundo). Desde 03/12/2026 guarda também a chave da **folha do Connect** (origem `connect`): `connect:<projeto do Connect>:<vencimento>`, um lançamento por projeto × data de pagamento (`services/connect_payroll.py`, [ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)); a mesma unicidade impede duas rodadas de criarem a mesma conta. Nulo nas contas de outra origem.

**`payables.payOn`** (Date, nulo): o "Pagar em", a data prevista de pagamento. Só informa; nada usa para filtrar ou pagar.

**`suppliers.code`** e **`customers.code`** (String(20), nulos): o código do cadastro, **gerado pelo sistema** (`0001`, `0002`...) e único (`uq_suppliers_code`, `uq_customers_code`, `uq_companies_code`). **`personType`** (String(2), nulo: `PJ` ou `PF`) em `suppliers`, `customers` e `companies`; PF nunca tem `document`. **`business_units.code`** (String(20), nulo, único `uq_business_units_code`): código gerado como os de fornecedor, cliente e empresa. **`cost_centers.code`** (String(20), nulo, único `uq_cost_centers_code`) e **`cost_centers.parent_id`** (FK para a própria tabela, `ondelete=RESTRICT`, nulo = centro principal; só dois níveis, garantido no serviço): principal `001`, sub-centro `001.001` (código do superior, ponto e 3 dígitos). O nome deixou de ser único na tabela toda: é único entre os principais (`uq_cost_centers_name_root`, índice parcial `parent_id IS NULL`) e dentro de cada superior (`uq_cost_centers_name_parent`, parcial `parent_id IS NOT NULL`). **`customers`** ganhou a ficha completa (migration `b8e0a2c4d6f1`): `stateRegistration` (IE; RG e CPF nunca), `phone2`, `phone3`, `emailAlt`, `notes` e o endereço opcional (`addressCountry`, `addressZip` só com os 8 números, `addressStreet`, `addressNumber`, `addressComplement`, `addressDistrict`, `addressCity`, `addressState` com a UF). **`customer_attachments`** guarda os documentos do cliente como `payable_attachments` e `receivable_attachments` (arquivo cifrado no cofre, remoção lógica, sem `DELETE` para a role da app); cliente com documento conta como em uso e não se exclui. **`record_counters`** (`kind` chave, `lastValue`) guarda o último número de cada cadastro, travado com `FOR UPDATE` na criação: o código não repete nem volta atrás, mesmo depois de excluir. O centro de custo usa `costCenters` para os principais e `costCenters:{id do principal}` para os sub-centros de cada um (a migration `e5b7d9f1a3c5` numera os centros que já existiam como principais, por ordem de criação, e cria os contadores). **`companies`** ganhou `code` (String(20)), `nickname` (String(100)) e `document` (String(14), só CNPJ, índice único parcial `uq_companies_active_document` entre as ativas), e `name` passou a String(200). **Cadastro como no sistema antigo** (migration `e6a1c9d3b7f2`, 24/11): `companies.legacyCode` (String(20)) e `companies.stateRegistration` (String(30)); `business_units.legacyCode` (String(20)), `nickname` (String(100)), `document` (String(14), só CNPJ e **sem índice único**: a unidade pode repetir o CNPJ da empresa) e `stateRegistration` (String(30)); `cost_centers.legacyCode` (String(20)); `customers.legacyCode` (String(20)) e `customers.origin` (String(100)); `suppliers` ganhou a ficha do cliente com os mesmos tamanhos (`stateRegistration`, `phone2`, `phone3`, `emailAlt`, `notes`, o endereço, `origin` e `legacyCode`). **`expense_category_groups`** (`code` String(20) único, `name`, `active`) guarda os grupos do plano de contas, que nunca recebem lançamento; **`expense_categories.group_id`** (FK, `ondelete=RESTRICT`, nulo = sem grupo) liga a conta ao grupo, e o código da conta deixou de ser único na tabela toda: é único entre as sem grupo (`uq_expense_categories_code_root`, parcial `group_id IS NULL`) e dentro de cada grupo (`uq_expense_categories_code_group`, parcial `group_id IS NOT NULL`). **`projects`** ganhou `company_id` (FK, `ondelete=RESTRICT`: a empresa da unidade, gravada a cada salvar), `notes` (String(1000)) e `legacyCode` (String(20)); o número deixou de ser único na tabela toda: é único dentro da empresa (`uq_projects_code_company`, parcial `company_id IS NOT NULL`) e entre os sem empresa (`uq_projects_code_root`, parcial `company_id IS NULL`, os que chegaram do Connect sem unidade); o serviço também não deixa o mesmo número numa empresa se ele já existe sem empresa. **`bank_accounts`** ganhou `legacyCode` (String(20)) e `impactsCashFlow` (Boolean, padrão verdadeiro), e `accountType` passou a `cc`, `ci`, `interna` ou `credito` (a migration converte corrente, aplicacao e caixa). O `legacyCode` é o código no sistema antigo, à parte do `code` gerado; todos nulos. As telas mostram a empresa por `Company.label` (o apelido; sem apelido, o nome).

**Projeto do Connect com empresa** (migration `a7c9e1f3b5d2`, 01/12, [ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)):
- `companies.connectCompany` (String(20), nulo): `pesquisemais` ou `ihea`, com índice único parcial `uq_companies_connect_company`;
- `projects.connect_project_id` (Integer, nulo): o projeto do Connect que criou este, com índice único parcial `uq_projects_connect_project`; só os marcados a sincronização atualiza;
- `project_refs.connectUpdatedAt` (DateTime com fuso, nulo): de onde a busca periódica continua.

**Projeto do Connect sem empresa** (migration `c3e5a7b9d1f4`, 04/12): saem `companies.connectCompany` (com o índice `uq_companies_connect_company`) e `project_refs.company`. O Connect não manda mais a empresa que fatura; o projeto do Connect entra com `company_id` nulo e ganha a empresa da unidade escolhida aqui.

Nenhuma delas é dado pessoal.

**O que o Connect manda do projeto** (migration `b9d1f3a5c7e0`, 02/12), em `project_refs`, só para mostrar. São todas nulas:
- `code` e `roc` (String(30));
- `status` (String(20): `active`, `finished`...);
- `clientCode` (String(10)) e `clientName` (String(120)): o cliente é uma empresa contratante, não dado pessoal;
- `startDate` e `finishDate` (Date);
- `valuePerInterview` (Numeric(12,2));
- `budget` (Numeric(14,2); nulo = sem limite).

**`projects`** ganhou o padrão do lançamento (migration `e1a3c5e7f9b2`, [ADR 0021](../architecture/adr/0021-projeto-cadastrado-no-financeiro-provisorio.md)): `customer_id`, `unit_id` e `cost_center_id` (FKs nulas, `RESTRICT`: cadastro usado como padrão de projeto conta como em uso). O financeiro cadastra o projeto por enquanto; `code` continua único. Nada liga `projects` a `project_refs` ainda (plano futuro). Desde 18/11 (migration `bfbdd899da05`) tem também **`active`** (Boolean, padrão `true`): o inativo some das escolhas de lançamento novo, e as contas já lançadas nele continuam; projeto só se exclui sem `payable_allocations` nem `receivables`.

**Níveis de acesso e demandas** (migration `c4e8a2f6b913`, [ADR 0023](../architecture/adr/0023-tres-niveis-de-acesso-e-telas-por-pessoa.md)): `users.role` aceita `superadmin`, `admin` e `financeiro`; `users.blockedScreens` (`String(300)`, padrão vazio) guarda as telas bloqueadas da pessoa, separadas por vírgula. `demands`: `kind` (`nova`, `bug`, `regra`), `description` (texto), `page` (a tela de onde veio), `user_id` (RESTRICT), `fileName`, `contentType`, `size`, `fileKey` (único, no cofre `demand/<id>/`), `fileSha256` e `createdAt`. O anexo é cifrado no cofre, como os das contas. A migration `d5f9b3a7c1e4` acrescenta `doneAt` e `done_by_user_id` (RESTRICT): a demanda concluída pelo super admin, que avisa quem abriu.

**Senha inicial de primeiro acesso** (migration `a7d3e5f9c2b4`, 25/11, [acesso-e-auditoria](../specs/acesso-e-auditoria.md)): `users.mustChangePassword` (Boolean, padrão falso): a conta nasceu com uma senha inicial, e o login pede a senha nova antes do autenticador. As contas que já existiam ficam com falso.

**Linha do DRE** (migration `e5c9a1b7d2f4`, 27/11, [ADR 0030](../architecture/adr/0030-dre-com-linhas-fixas-ligadas-pelo-plano-de-contas.md)): `expense_category_groups.dreLine` e `expense_categories.dreLine` (String(30), nulos; na conta, nulo = a do grupo). A migration preenche os grupos e contas vindos do sistema antigo.

**Acesso por empresa** (migration `d4b8f2c6a9e3`, 27/11, [ADR 0029](../architecture/adr/0029-acesso-por-empresa-com-filtro-central.md)): `users.companyAccess` (String(1000), nulo = todas as empresas; senão os ids separados por vírgula). Ninguém perde acesso na atualização.

**Passeios já vistos** (migration `f2a4c6e8b0d3`, 09/12, [ADR 0014](../architecture/adr/0014-passeio-de-introducao-com-driver-js.md)): `users.toursSeen` (Text, padrão vazio): os passeios que a pessoa já viu, separados por vírgula (`geral` e o endereço de cada tela; `*` é todos). A migration marca `*` em quem já entrou alguma vez (`lastSignedInAt`); quem ainda não entrou e quem é cadastrado depois começa vazio. `POST /auth/me/tours` acrescenta um.

**Baixa de incentivos pelos comprovantes** (migration `c9f2a7d4e1b6`, 27/11, [ADR 0028](../architecture/adr/0028-baixa-de-incentivos-pelos-comprovantes-casados-pela-chave.md)): `payable_items.pix_hash` (String(64), índice, o HMAC da chave normalizada), `payables.paidByReceipts` (Boolean, padrão falso: a baixa só sai pelos comprovantes), `payable_payments.item_id` e `payable_attachments.item_id` (FK para `payable_items`, SET NULL, índice: o Pix e o comprovante de cada pessoa).

**Formas de pagamento do sistema antigo** (migration `b8e4f1a2c3d5`, 27/11, [cadastros-e-dimensoes](../specs/cadastros-e-dimensoes.md)): só dados, sem tabela nova. Cadastra em `payment_methods` as 16 formas da baixa do SGE4B (PIX, TED, Boleto, cartões e as outras), quando ainda não existem (sem diferença de maiúscula). O `downgrade` tira só a que nada usa.

**Grupo Despesas Veículos** (migration `d9e1f3a5c7b9`, 09/12, [cadastros-e-dimensoes](../specs/cadastros-e-dimensoes.md)): só dados, e só no plano de contas do sistema antigo (com o grupo 013). Cria em `expense_category_groups` o grupo `015` "Despesas Veículos" (`dreLine` = `administrativas`; o próximo código livre se o 015 já existir), muda para ele a conta "Imposto - IPVA" (mesmo id e mesmo nome, que a importação do relatório antigo usa; código `015.001`) e cria "Licenciamento" e "Multas". Sem o IPVA antigo, cria um "IPVA". Não repete grupo nem conta. O `downgrade` devolve o IPVA ao 013 (`013.012`, ou o primeiro código livre do 013) e tira as contas novas e o grupo só se nada os usa.

**`trusted_browsers`** (migration `f3b5d7e9a1c2`, [ADR 0022](../architecture/adr/0022-navegador-liberado-por-cookie.md)): os navegadores de cada conta. `user_id` (CASCADE), `tokenHash` (SHA-256 do cookie `financeiro_navegador`, único; o valor nunca é guardado), `label` ("Chrome no Windows"), `ipMasked` (como `login_events`), `status` (`pendente`, `liberado`, `recusado` ou `revogado`), `requestedAt`, `decidedAt`, `decided_by_user_id` (RESTRICT; nulo no primeiro navegador, liberado sozinho) e `lastSeenAt`. A role da app não tem `DELETE` nesta tabela.

**`receivable_attachments`**: igual a `payable_attachments`, com `receivable_id` (RESTRICT) no lugar de `payable_id`; o arquivo vai para a chave `receivable/{id}/...` do mesmo bucket. As duas tabelas têm `kind` (`nota`, `boleto`, `contrato`, `comprovante`, `recibo`, `planilha` ou `outro`, padrão `outro`). A role do app não apaga linha de nenhuma delas.

**`payable_attachments`**: `payable_id` (RESTRICT), `name`, `contentType`, `size`, `fileKey` (único: o nome do objeto no bucket), `fileSha256`, `uploaded_by_user_id` (RESTRICT), `createdAt`, e a remoção lógica `deletedAt`, `deleted_by_user_id` (RESTRICT) e `deletedReason`. O arquivo cifrado mora no bucket, nunca no banco. A role da app não tem `DELETE` nesta tabela.

**`payable_adjustments`** e **`receivable_adjustments`**: acréscimos, descontos e impostos lançados um a um na conta ou no título. `payable_id` / `receivable_id` (CASCADE), `kind` (`acrescimo`, `desconto` ou `imposto`), `description` e `amount` (positivo). O líquido (valor principal + acréscimos − descontos − impostos) não é gravado: sai destas linhas. Quem mexe nas listas troca a lista inteira, e o histórico da conta guarda o antes e o depois dos totais.

**`payment_requests`** (no código, no lugar do `outbox_events` para a baixa): um pedido de baixa ao Connect por comprovante pago. `receipt_id` (RESTRICT, único), `paymentRef` (único, `fin-pay-NNNNNN`, é o `Idempotency-Key`), `status` (`pendente_envio → enviada → aplicada | recusada`), `attempts`, `lastError` (só o código do erro), `sentAt`, `appliedAt`. `receipt_batches.payable_id` (RESTRICT, nulo) liga o lote ao lançamento de onde o PDF foi enviado. A recusada marcada como resolvida guarda `resolvedAt`, `resolved_by_id` (RESTRICT) e `resolutionNote` (migration `f2a8c4d6e1b3`, 30/11); o `status` não muda. Desde a fase 4, `desfeita` quando o Connect desfez a baixa.

**`payment_reversals`** (fase 4, migration `e7a9c1b3d5f8`, 07/12): um pedido para desfazer uma baixa no Connect. `request_id` (FK `payment_requests.id`, RESTRICT), `reversalRef` (único, `fin-rev-NNNNNN`, é o `Idempotency-Key`), `reason` (`bank_reversal` ou `wrong_match`), `note` (String(255), vai ao Connect; o servidor recusa CPF e cara de chave Pix), `reversedOn` (Date), `requested_by_id` (FK `users.id`, RESTRICT), `status` (`pendente_envio → enviada → aplicada | recusada`), `attempts`, `lastError` (só o código do erro, ou `periodo_fechado` quando o mês fechou antes de aplicar aqui), `sentAt`, `appliedAt`, `createdAt`. Índice parcial único `uq_payment_reversals_request_open`: um pedido não recusado por baixa.

**`notifications`**: avisos dentro do sistema. `user_id` (CASCADE), `type`, `title`, `body`, `link`, `readAt`. Só texto de tela, sem dado pessoal de entrevistador.

**`outbox_events`**: eventos para o Connect, no padrão de `notification_deliveries`.

| Coluna | Tipo | Motivo |
|---|---|---|
| `eventType` | String(60) | ex.: `finance.batch.confirmed` |
| `aggregateId` | Integer | id do lote |
| `payload` | JSON | só ids e valores, **sem dado pessoal** |
| `idempotencyKey` | String(64), unique | vai no cabeçalho `Idempotency-Key`; repetir não paga de novo |
| `status` | String(20), index | `pendente → enviado | falhou | descartado` |
| `attempts` | Integer | |
| `lastError` | String(255) | só código/tipo |
| `nextAttemptAt` | DateTime(tz), nullable | backoff |
| `sentAt` | DateTime(tz), nullable | |

**`inbound_events`** (migration `e8b0c2d4f6a8`, fase 2, [ADR 0032](../architecture/adr/0032-eventos-do-connect-aviso-guardado-e-conferencia-em-divergencias.md)): os avisos do Connect, pelo webhook ou pelo feed `GET /events`.

| Coluna | Tipo | Motivo |
|---|---|---|
| `eventId` | String(64), unique | o `eventId` do corpo assinado (igual ao `X-Event-Id`); deduplica reentrega e o que o feed traz de novo |
| `seq` | BigInteger, index | ordem do aviso no Connect; trata na ordem |
| `type`, `version` | String(60), Integer | ex.: `interviews.launched`, versão 1 |
| `occurredAt` | DateTime(tz) | quando aconteceu no Connect |
| `connect_project_id` | Integer, nullable | o projeto a reler (folha ou projetos) |
| `paymentRef` | String(64), nullable | a baixa avisada (`payment.applied`, `payment.reversed`) |
| `connect_interviewer_id` | Integer, nullable | só no `interviewer.pix_changed` (migration `d5f7a9b1c3e6`, fase 3): a pessoa que trocou a chave |
| `source` | String(10) | `webhook` ou `feed` |
| `receivedAt` | DateTime(tz) | |
| `processedAt` | DateTime(tz), nullable, index | nulo = esperando a rodada |
| `outcome` | String(20), nullable | `feito` ou `ignorado` (nota fiscal sem projeto, tipo desconhecido, versão nova, folha desligada) |

O resto do `data` não é guardado. A linha tratada há mais de 35 dias é apagada na leitura do feed e na rodada dos avisos (o Connect guarda 30 dias e reenvia por até ~17 h).

**`integration_call_logs`** (migration `a8c0e2f4b6d9`, fase 5, 07/12): uma linha por chamada da integração com o Connect. Cada tentativa do Financeiro ao Connect é uma linha (`services/connect_http.py`, com `on_call`), e cada aviso no webhook também (`api/connect_events.py`). Lida pelo `make chamadas-connect` ([virada do Connect](../operations/virada-do-connect.md)).

| Coluna | Tipo | Motivo |
|---|---|---|
| `direction` | String(10) | `saida` (Financeiro → Connect) ou `entrada` (webhook) |
| `method` | String(10) | `GET` ou `POST` |
| `route` | String(120) | a rota no modelo, sem ids nem query (`/integrations/v1/payments/{id}/reversal`): todo trecho fora da lista conhecida vira `{id}` |
| `status` | Integer, nullable | o HTTP da resposta; nulo quando ela não veio |
| `failure` | String(20), nullable | só sem resposta: `sem_conexao` (nem conectou: o pedido não saiu), `tempo_esgotado` (conectou e a resposta não veio) ou `erro_de_rede` (a conexão caiu no meio). Nos dois últimos, um POST pode ter sido aplicado. Nunca a mensagem do erro, que traz o endereço |
| `durationMs` | Integer | quanto a tentativa levou |
| `requestId` | String(64), nullable | na saída, o `X-Request-Id` (o Connect grava o mesmo no log dele); na entrada, o `eventId` do corpo conferido (nulo no aviso recusado) |
| `attempt` | Integer | a tentativa da mesma chamada (1, 2, 3; a repetida depois do 401 conta) |
| `createdAt` | DateTime(tz), index | |

Corpo, parâmetros, token e cabeçalhos nunca entram. O registro nunca derruba a chamada: se falhar, só um aviso vai para o log.

- **Como grava:** a tentativa da API vai para uma fila em memória, e uma thread só grava em lote, com uma conexão por vez. A chamada não espera o banco, não usa conexão do pool das requisições e não segura a trava do token. Com o banco fora do ar, o lote que a thread já tirou da fila se perde, com um aviso no log (com o banco parado, a API inteira está parada); fila cheia (10 mil, a thread presa num banco que não responde) também perde a tentativa. A limpeza roda numa transação à parte: se ela falhar, as linhas novas ficam. O webhook grava na sessão da própria requisição.
- **Quanto tempo:** a mesma thread apaga, de hora em hora, as **leituras que deram certo** (`GET` abaixo de 400) de mais de **7 dias** e o resto de mais de **90 dias**. Ela acorda sozinha mesmo sem chamada; só não roda depois de uma subida da API sem nenhuma chamada ao Connect. Por isso a tabela não leva o `REVOKE` da auditoria.
- **Volume:** a folha relê cada projeto pronto a cada minuto, cerca de 1.440 × (projetos + 1) leituras por dia. Com 50 projetos, ~73 mil linhas por dia e ~520 mil nos 7 dias, mais as escritas, falhas e avisos dos 90 dias. O aviso recusado antes da rota (413 por tamanho, 429 por excesso) não vira linha. O `make conferir-connect` não grava aqui (só lê).

**`payables.sheetGeneratedAt` e `payables.sheetStaleAt`** (migration `d5f7a9b1c3e6`, fase 3, DateTime(tz), nullable): na conta Do Connect, quando a planilha de pagamento foi baixada pela última vez (gravada antes de pedir as chaves) e quando a conta mudou depois dela (chave Pix trocada no Connect, valor, pessoas ou conta cancelada: `services/sheet_marks.py`). Baixar a planilha de novo limpa a marca anterior a ela.

**`connect_feed_cursor`** (mesma migration): uma linha (`id = 1`) com o `seq` até onde o feed foi lido e `readAt`. Fica separado de `inbound_events`: o aviso que chegou pelo webhook não prova que o feed leu os anteriores.

**`connect_reconciliation_diffs`** (mesma migration): a diferença que a conferência diária achou entre o espelho e o Connect, mostrada em Divergências. `project_ref_id` (RESTRICT), `firstSeenOn` e `lastSeenOn` (Date), `message` (String(500): contagem e soma por situação, sem nome nem chave), `resolvedAt`, `resolved_by_id` (RESTRICT), `resolutionNote` (String(500), recusa CPF e chave Pix) e `createdAt`. Índice único parcial `uq_connect_reconciliation_diffs_open` em `project_ref_id` com `resolvedAt` nulo: uma linha aberta por projeto, que a conferência do dia seguinte atualiza.

**`idempotency_keys`**: só se alguém chamar escrita do Financeiro por API.

| Coluna | Tipo | Motivo |
|---|---|---|
| `service_client_id` | FK `service_clients.id`, `CASCADE` | chave vale por cliente |
| `key` | String(64) | unique com o cliente |
| `requestHash` | String(64) | mesma chave com corpo diferente = 422 |
| `responseStatus` | Integer | |
| `responseBody` | JSON | devolvido na repetição |
| `expiresAt` | DateTime(tz) | 24 h |

**`service_clients`**: contas de serviço que chamam o Financeiro (proposta de `docs/architecture/integracao-entre-sistemas.md`, **não existe hoje** em nenhum dos dois).

| Coluna | Tipo |
|---|---|
| `name` | String(100) |
| `scopes` | JSON (ex.: `["finance:read"]`) |
| `secretHash` | String(64), unique (`hash_token`, mostrado uma vez) |
| `active` | Boolean |
| `lastUsedAt` | DateTime(tz), nullable |

As credenciais do Financeiro **no Connect** ficam no `.env` (`CONNECT_CLIENT_ID`/`SECRET`), não em tabela.

**`stored_files`**: só se algum arquivo for guardado.

| Coluna | Tipo | Motivo |
|---|---|---|
| `bucket` / `objectKey` | String(100) / String(255) | `receipts/{batch_id}/{uuid}.bin` |
| `contentType` | String(100) | |
| `sizeBytes` | Integer | |
| `sha256` | String(64) | integridade (do conteúdo original) |
| `wrappedKey` | String | chave do arquivo cifrada com `encrypt_payload` |
| `uploaded_by_user_id` | FK `users.id`, `SET NULL` | |
| `retainUntil` | Date, nullable | retenção definida pelo DPO |
| `deletedAt` | DateTime(tz), nullable | apagado do bucket, linha fica para auditoria |

**Auditoria** (append-only, `REVOKE UPDATE, DELETE` da role da app):

| Tabela | Colunas | Quando grava |
|---|---|---|
| `pii_access_logs` | `connect_user_id` Integer (pessoa cujo dado saiu), `accessed_by_user_id` FK `RESTRICT`, `fields` JSON (`["pixKey"]`), `purpose` String(60) (`payment_sheet`), `accessedAt` | cada chave Pix buscada no Connect e entregue a alguém |
| `export_logs` | `user_id` FK `RESTRICT`, `exportType` String(60), `filters` JSON, `rowCount` Integer | cada planilha/CSV com dado pessoal |
| `file_access_logs` | `stored_file_id` FK `RESTRICT`, `user_id` FK `RESTRICT`, `action` String(20) (`upload`, `download`, `delete`) | cada acesso a arquivo |
| `batch_status_logs` | `batch_id` FK `RESTRICT`, `changed_by_user_id` FK `SET NULL`, `previousStatus`, `newStatus` | confirmar, cancelar, descartar comprovante |

## Checklist

- [ ] Database `financeiro` com roles próprias, nenhuma superuser; a role da app não tem `CONNECT` no database do Connect.
- [ ] Migrations rodam com a role de migração; a app só tem DML.
- [ ] Toda FK tem `ondelete` explícito, verificado por teste que percorre `Base.metadata`; prova de pagamento e auditoria com `RESTRICT`.
- [ ] Ids do Connect em colunas `connect_*_id` sem FK; nenhuma tabela de pessoa ou chave Pix copiada.
- [ ] Dinheiro em `Numeric(10,2)`/`Numeric(12,2)`; instantes em `DateTime(timezone=True)`; datas de pagamento em `Date`.
- [ ] Índice parcial único em `payment_receipts.e2eId` só entre pagos, com `postgresql_where` e `sqlite_where`; `receipt_allocations.payable_item_id` único entre as não desfeitas (`reversedAt IS NULL`).
- [ ] Cada migration tem `downgrade` funcional e o model importado em `alembic/env.py`; uma head só.
- [ ] CI com Postgres 16: `upgrade head`, `alembic check`, `downgrade -1`, `upgrade head`, contagem de heads = 1.
- [ ] CPF só como HMAC; nome do recebedor cifrado com AES-GCM; chave Pix do comprovante só hash + máscara.
- [ ] Tabelas de auditoria sem `UPDATE`/`DELETE` para a role da app; planilha grava `pii_access_logs` por pessoa e `export_logs` por exportação.
- [ ] Arquivo guardado só com envelope AES-GCM + SSE-KMS e linha em `stored_files`; download só pela API, com `file_access_logs`.
- [ ] `outbox_events.idempotencyKey` e `inbound_events.eventId` únicos.

**Contas a receber (código, fatia 1):** `customers` (apelido, nome, CNPJ único entre os ativos, contato; sem CPF), `receivables` (cliente, projeto único e **opcional** (`project_id` nulo em receita sem projeto, migration `a4c6e8f0b2d4`), empresa, unidade, centro de custo, conta de receita, contrato, documento, emissão, vencimento, competência, `amount` valor principal (e `withheld`, o campo antigo de abatimentos, hoje sem uso: os abatimentos viraram impostos em `receivable_adjustments`); `canceledAt` e `deletedAt` lógicos), `receivable_payments` (recebimento e estorno, `reverses_id` único, nunca apagado) e `receivable_events` (histórico). `expense_categories.kind` (`despesa` ou `receita`).

`receivables.series_id` (RESTRICT, nulo em título avulso) e `receivables.seriesIndex` ligam o título à mesma `payable_series` do Contas a pagar (parcelas e recorrência da receita).

`holidays` (migration `b6d8f0a2c4e6`, ADR 0015 e 0024): feriado cadastrado, com `day`, `name`, `scope` (nacional, estadual ou municipal), `uf`, `city` e `source` (`brasilapi`, `feriados.dev` para os estaduais e municipais das capitais, ou `manual`), único em (`day`, `name`). Dado público, sem dado pessoal. Os feriados daqui somam aos nacionais fixos e à Páscoa de `core/business_days.py` no cálculo de dia útil.

`tax_rates` (migration `a7c3e9d15b42`): o percentual de cada imposto retido que a conta a receber nova já traz calculado (até 08/12/2026, a conta a pagar nova). Campos: `code` único (`pis`, `cofins`, `csll`, `ir`), `rate` (`Numeric(5,2)`, em %) e `updatedAt`. Sem linha, vale o padrão de `services/tax_rates.py`. A troca vai para `record_events` (`kind = taxRates`). Sem dado pessoal.

**Conta bancária e extrato (PF-69, migration `d8f0b2c4e6a8`, ADR 0016):** `bank_accounts` ganha `bankName`, `agency`, `accountNumber`, `accountType` (`corrente`, `aplicacao` ou `caixa`), `openingBalance` (Numeric 14,2, zero por padrão) e `openingDate`. `bank_statements` guarda cada importação (`bank_account_id` RESTRICT, `filename`, `fileHash`, `fileFormat`, `periodStart`, `periodEnd`, `newLines`, `duplicateLines`, `imported_by_id`) e `bank_transactions` cada linha (`bank_account_id` e `statement_id` RESTRICT, `postedOn`, `amount` com sinal, `description_enc` **cifrada**, `externalId`, `dedupeKey`), única em (`bank_account_id`, `dedupeKey`). Só recebem linhas novas: a role da app não faz `UPDATE` nem `DELETE`. O arquivo do extrato não é guardado.

**Conciliação do extrato (PF-70 fatia 1, migration `e9a1c3e5b7d9`):** `bank_reconciliations` é o **estado de agora** de cada linha: `bank_transaction_id` (RESTRICT, **única**: uma conciliação por linha), `kind` (`lancamento` ou `excecao`), `classification`, `payable_id`, `payable_item_id` (**único**: uma pessoa casa com uma linha), `receivable_id`, `nfNumber`, `nfIssuedOn`, `note` (o motivo da exceção) e `reconciled_by_id`; o banco confere com um `CHECK` que exceção não tem lançamento e que lançamento tem exatamente um destino (a pagar **ou** a receber). Desfazer apaga a linha daqui. `bank_reconciliation_events` é o histórico, **só de inserção** (a role da app não faz `UPDATE` nem `DELETE`): `bank_transaction_id`, `user_id` e `text`, que nunca leva o texto da linha do extrato.

**Fechamento do mês (PF-72, migration `f1c3e5a7b9d1`):** `period_closings` é o **estado de agora** (`company_id` RESTRICT, `month` AAAA-MM, `closed_by_id`, **única** em `company_id` + `month`); reabrir apaga a linha daqui. `period_closing_events` é o histórico, **só de inserção** (a role da app não faz `UPDATE` nem `DELETE`): `company_id`, `month`, `user_id` e `text` (fechou, reabriu com o motivo, baixou a planilha). A trava (`services/period_lock.py`) consulta `period_closings` em cada baixa, estorno, recebimento, lançamento novo, conciliação e importação de linha de extrato.
