# Spec: Pagamentos a pagar

Contrato do espelho de itens a pagar, do resumo financeiro do projeto, da planilha de pagamentos e dos avisos de pagamento. A referência é o comportamento atual do Connect ([handoff/08 §1, §7, §8](../handoff/08-dominio-e-codigo-atual.md)).

## Comportamento

- **Ponto de entrada do pagamento:** o item a pagar de entrevistadores chega **como lançamento agrupado em [contas-a-pagar](contas-a-pagar.md)** (um por projeto × data de pagamento, com um item por pessoa). A planilha de pagamentos e o envio dos comprovantes saem desse lançamento; o financeiro não precisa abrir uma tela de projeto para pagar [Kickoff 03/11 8:26–10:53].
- **Lista de projetos** (`/financeiro`), agora o **relatório do projeto** ([relatorios-e-analises](relatorios-e-analises.md)): projetos do Connect com item a pagar ou baixa nos últimos 30 dias, com lançado, pago, a pagar, orçamento e saldo. Serve para acompanhar e fechar relatório, não para pagar [Kickoff 03/11 12:41–13:23].
- **Resumo do projeto** (`GET /projects/{projectId}/finance/summary`):
  - orçamento, lançado, pago, a pagar e saldo;
  - total e quebra por entrevistador, com nome e chave **mascarada** vindos do Connect (`interviewers:read`).
  - `projectId` é o id do projeto no Connect.
- **Espelho** (`payable_items`): uma linha por entrevista com valor, alimentada pelos eventos e pela sincronização ([integracao-com-o-connect](integracao-com-o-connect.md)). Guarda só ids, valor, datas e status; sem nome e sem chave.
- **Planilha de pagamento da conta Do Connect** (fase 3, 04/12/2026; ver os Ajustes): em Contas a pagar, **Baixar planilha de pagamento** na conta Do Connect (projeto × data) com valor a pagar, para quem vê todas as empresas, com o código do autenticador de novo (`POST /payables/{id}/payment-sheet`):
  - arquivo `pagamento-PRJ-{código}-{aaaa-mm-dd}.xlsx` (a data da conta), aba "A pagar", com o projeto, a data e quem gerou na primeira linha;
  - uma linha por pessoa da conta ainda sem baixa, ordenada por nome: Nome, Tipo de chave Pix, Chave Pix (completa), Valor a pagar (R$, entrevistas e adiantamento da conta somados: um Pix por pessoa), Previsão de pagamento (a data da conta), Projeto (`PRJ-{código} {título}`) e **Atenção**;
  - linha Total no fim;
  - a chave vem do Connect na hora (`POST /projects/{id}/payment-sheet/with-pix`, só as pessoas da conta), só em memória: a planilha **não fica guardada nem anexada**, e o histórico da conta diz quem gerou, quando e quantas chaves vieram;
  - travada até a virada (`CONNECT_WRITES_ENABLED`), como a baixa.
- **Planilha desatualizada** (fase 3, 04/12, regra 8): a conta Do Connect cuja planilha foi baixada e que muda **depois** (uma pessoa sem baixa troca a chave Pix no Connect, o valor ou as pessoas mudam, o Connect cancela a conta) mostra "planilha desatualizada: baixe de novo" na lista, ganha uma linha no histórico (sem nome) e manda um aviso por conta, com o projeto e a data, que abre a conta. Baixar a planilha de novo tira a marca; paga ou cancelada, a conta perde a marca (não há outra planilha a baixar). Como a planilha não fica guardada, a marca é da conta; a planilha nova aponta, na coluna Atenção, quem trocou a chave desde a anterior.
- **Avisos** (no Financeiro; os outros avisos ficam no Connect):

| Tipo | Quando | Para quem | Título |
|---|---|---|---|
| `payment_pending` | evento `interviews.launched` com valor > 0 | admin e financeiro | "R$ X lançados a pagar em {projeto}" |
| `payment_due` | rotina diária: previsão até hoje + 3 dias, ou vencida; um aviso por projeto por dia | admin e financeiro | "Pagamento vencendo em {projeto} (dd/mm)" / "Pagamento atrasado em {projeto} (dd/mm)" |

## Regras

1. **A pagar** = item `a_pagar` no espelho (no Connect: entrevista `completed`, com `earnedValue`, sem baixa).
2. O valor é o `earnedValue` congelado no Connect. O Financeiro nunca recalcula valor.
3. A **previsão** (`dueOn`) vem calculada do Connect (lançamento em São Paulo + prazo **atual** do projeto). Mudou o prazo (`project.changed`), o Financeiro relê.
4. O orçamento, o lançado e o saldo vêm de `GET /projects/{id}/budget` do Connect. **O Financeiro não altera orçamento.**
5. Planilha:
   - **sem CPF**;
   - Nome, Tipo, Chave e Projeto gravados como texto literal (sem injeção de fórmula, e o `+55…` continua copiável);
   - a conta é feita em `Decimal`;
   - sem ninguém a pagar na conta, não sai planilha (409).
6. Auditoria da planilha:
   - o histórico da conta registra quem gerou, quando e quantas chaves vieram (Ajuste de 04/12);
   - o Connect grava a sua própria `pii_access_logs` por pessoa, com quem gerou (`onBehalfOf`).
7. A chave completa nunca é gravada no Financeiro (nem banco, nem log, nem cache, nem anexo); a resposta vai com `Cache-Control: no-store`.
8. Item com `status: removed` no Connect vira `cancelado` no espelho e sai da planilha. Se já estava numa planilha gerada, aparece aviso.
9. Rotina diária idempotente (confere tipo + título antes de criar).

## Casos negados

| Situação | HTTP | `detail` |
|---|---|---|
| Sem token | 401 | (padrão do login) |
| Quem não tem a tela Contas a pagar liberada baixa a planilha | 403 | Esta tela não está liberada para você. Fale com o administrador. |
| Conta que não existe | 404 | Lançamento não encontrado |
| Quem não tem autenticador (entrou por Google ou Microsoft) baixa a planilha | 403 | Para baixar a planilha com a chave Pix completa, cadastre o autenticador: ele pede o código de novo a cada planilha. |
| Connect fora do ar ao gerar a planilha | 503 | O P+ Connect não respondeu — tente de novo em alguns minutos |
| Limite diário de chaves completas atingido no Connect | 429 | Limite diário de consultas de chave Pix atingido — fale com o administrador |
| Planilha antes da virada (`CONNECT_WRITES_ENABLED=false`) | 409 | A planilha de pagamento com a chave Pix ainda não está ligada: ela liga no dia da virada, junto com a baixa pelo P+ Connect. |
| Planilha de conta que não é Do Connect | 409 | Só a conta Do Connect tem planilha de pagamento |
| Planilha de conta cancelada ou excluída | 409 | Conta cancelada ou excluída não tem planilha de pagamento |
| Planilha de conta em que todas as pessoas já têm baixa | 409 | Ninguém a pagar nesta conta: as pessoas dela já têm baixa |
| Código do autenticador errado ou em branco | 422 | Código de verificação inválido |
| Conta que vê só algumas empresas | 403 | Os comprovantes do Connect precisam de acesso a todas as empresas. Fale com o administrador. |
| O Connect recusou o pedido da planilha (escopo, projeto) | 409 | O P+ Connect recusou o pedido da planilha. Fale com o administrador. |

## Critérios de aceite

- [x] Uma conta Do Connect com 3 pessoas a pagar gera uma planilha com 3 linhas, chave completa, sem coluna de CPF e com total no fim; a pessoa com entrevistas e adiantamento sai num Pix só (`test_one_row_per_person_with_the_key_asked_now_and_nothing_kept`, E2E `planilha-de-pagamento.spec.ts`).
- [x] Nome "=1+1" e título "=HYPERLINK(...)" saem como texto no Excel (`test_a_name_that_looks_like_a_formula_stays_text`).
- [x] A chave não fica guardada nem vai para o log; o histórico da conta diz quem gerou e quantas chaves vieram; antes da virada, nada sai do Connect (`test_before_the_switch_no_key_leaves_the_connect`).
- [x] Cada download gera uma linha no histórico da conta (quem e quantas chaves) e pede as chaves ao Connect em nome de quem baixou (`test_one_row_per_person_with_the_key_asked_now_and_nothing_kept`).
- [x] Conta sem ninguém a pagar não gera planilha (`test_only_an_open_connect_account_with_someone_to_pay_has_a_sheet`).
- [ ] Uma entrevista validada no Connect aparece como item de um lançamento agrupado em Contas a pagar, sem o financeiro abrir tela de projeto.
- [x] Pessoa com NF pendente aparece na planilha com o aviso "NF pendente" (decisão do PO em 28/10/2026; `test_one_row_per_person_with_the_key_asked_now_and_nothing_kept`).
- [x] A conta que muda depois da planilha baixada (chave trocada, valor, cancelada) fica com a planilha desatualizada; a troca antes da planilha, ou de quem já tem baixa, não marca; baixar de novo tira a marca; a troca durante a geração marca (`test_a_key_changed_after_the_sheet_marks_it_outdated_until_a_new_one`, `test_a_key_changed_while_the_sheet_is_generated_keeps_the_mark`, `test_the_account_changing_after_the_sheet_marks_it_outdated`).
- [ ] Mudar o prazo do projeto no Connect de 30 para 15 dias muda a previsão no resumo e na planilha.
- [ ] Entrevista apagada no Connect some da lista a pagar.
- [ ] A janela de 3 dias do `payment_due`, o "atrasado" e o aviso único por projeto por dia têm teste.

## Onde está no código

- Destino: `backend/api/payments.py`, `backend/services/payment_sheet.py`, `backend/services/payables.py`, `backend/models/payable_item.py`, `backend/models/project_ref.py`, `backend/services/finance_notifications.py`
- Frontend: `frontend/src/app/financeiro/page.tsx`, `frontend/src/app/financeiro/projetos/[id]/page.tsx`
- Testes: `backend/tests/test_payment_sheet.py`, `test_payables_sync.py`, `test_finance_notifications.py`
- Referência no Connect: `services/payment_sheet.py`, `services/finance.py` (resumo), `services/finance_notifications.py`; testes `test_verif_financeiro.py`, `test_semana1.py`, `test_verif_orcamento_notificacoes.py`

## Ajustes

- 2026-12-04 (**planilha de pagamento da conta Do Connect**, fase 3 da integração, pedido do Bruno: "a fase 3 começando pela planilha do banco"). O spec omitia ou contradizia pontos que o lançamento por projeto × data (03/12) e a folha com chave do Connect (4.11, 01/12) mudaram; ficou o mais seguro e coerente:
  - **sai da conta, não do projeto:** o botão fica na conta Do Connect, e o valor de cada pessoa é o da conta (o que vence naquela data), não o "a pagar" do projeto inteiro. Assim o Pix bate com a conta e com a fila da conciliação. O "a pagar" do projeto que o Connect devolve vira conferência: se for menor que o valor da conta, a linha sai com "O Connect tem R$ X a pagar a esta pessoa no projeto: confira antes de pagar";
  - **a chave vem pela folha com chave do Connect** (`payment-sheet/with-pix`, `purpose=payment_sheet`, só os ids da conta, em partes de 200), em nome de quem baixou (`onBehalfOf`). A coluna Atenção avisa "Saldo negativo no Connect: não pagar", "Sem chave Pix no Connect", "O Connect não tem nada a pagar a esta pessoa" e "NF pendente" (a NF pendente não tira a pessoa, decisão de 28/10);
  - **a planilha não fica anexada à conta**, como pedia o kickoff de 03/11: guardar o arquivo guardaria a chave completa, que nunca é gravada no Financeiro (AGENTS.md, contrato do Connect 4.11). O histórico da conta registra quem gerou, quando e quantas chaves vieram; cada acesso por pessoa fica na trilha do titular no Connect. Isso faz o papel do `export_logs` e do `pii_access_logs` do desenho anterior;
  - **saem as colunas de entrevistas, primeira e última entrevista:** a conta guarda o valor por pessoa, e a contagem do Connect é do projeto inteiro, não da data;
  - **quem baixa:** quem vê Contas a pagar e todas as empresas, com o código do autenticador de novo, como no Confirmar baixa (quem entrou por Google ou Microsoft sem autenticador segue sem o código, Q20);
  - **travada até a virada** (`CONNECT_WRITES_ENABLED`), como a baixa: cada chave entra na trilha do titular no Connect e gasta o teto diário;
  - a marca "chave alterada depois da planilha" fica para o item "chave trocada" da fase 3.
  - **Revisão de 04/12:**
    - a chave completa **pede o autenticador**: quem entrou por Google ou Microsoft sem ele recebe 403 (a exceção da Q20 vale só para a baixa; spec acesso-e-auditoria);
    - o código errado responde **422**, não 401, para a tela não confundir com sessão vencida e contar o erro duas vezes (vale também para o Confirmar baixa);
    - a linha que não se paga (saldo negativo, ou nada a pagar no Connect) sai **sem valor**, com o valor da conta na coluna Atenção, e o **Total é só o que se paga**;
    - a janela avisa se a planilha da conta **já foi baixada** (data e hora), e a coluna Atenção aponta quem **trocou a chave** desde a planilha anterior. Bloquear a segunda planilha ou pedir confirmação ficou para a Vivi (Q83);
    - a marca virou **planilha desatualizada** (regra 8): vale para chave trocada, valor ou pessoas mudados e conta cancelada; a data da planilha é gravada antes de pedir as chaves, e a troca durante a geração marca a conta;
    - caractere de controle num nome é tirado antes de ir para o arquivo (antes dava erro 500 com o nome no log);
    - **limite:** a nota enviada no Connect (`interviewer.fiscal_changed`) não muda a conta que já tem alguma baixa, que fica congelada como a folha; a nota nova aparece só na conta seguinte.

- 2026-11-03: o pagamento de entrevistadores passa a chegar **como lançamento agrupado em Contas a pagar**, e a tela de projeto vira relatório ([kickoff com o financeiro](../transcricoes/2026-11-03-kickoff-com-o-financeiro.md), K1, K2, K4). As rotas `/projects/{projectId}/finance` continuam; a tela é que muda de lugar.
- 2026-10-28: a NF pendente é só aviso e não tira a pessoa da planilha (decisão do PO em 28/10/2026, ver [documentos-fiscais](documentos-fiscais.md)).
