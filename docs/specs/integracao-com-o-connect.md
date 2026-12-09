# Spec: Integração com o Connect (lado do Financeiro)

Contrato do que o **Financeiro** implementa para conversar com o P+ Connect. Desde 01/12/2026 o contrato dos dois lados é **um só**: o `docs/integracao/contrato-api.md` do repositório do Connect e os exemplos de `contract/v1/`, **copiados** em `backend/tests/contract/v1/` e conferidos pelo `tests/test_contract_v1.py` ([ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)). Se este spec e o contrato discordarem, vale o contrato, e este spec é corrigido. O [handoff/07](../handoff/07-integracao-com-o-connect.md) e o guia do dev ficam como histórico.

## Comportamento

- **`ConnectClient`** (`requests`, `services/connect_http.py`):
  - token de serviço (`client_credentials`) em cache na memória, renovado 60 s antes de expirar, com trava (o laço em segundo plano e as requisições dividem o token);
  - `X-Request-Id` (uuid) em toda chamada da API, que vai no log de erro e na recusa;
  - toda resposta lida e todo pedido montado pelos modelos do contrato (`schemas/connect_contract.py`);
  - em produção, `https`, ou `http://` só na rede Docker interna (`connect-prod-api`, `connect-dev-api`);
  - escrita (baixa, cancelamento, chave completa) travada até a virada (`CONNECT_WRITES_ENABLED`);
  - timeout de 10 s em toda chamada;
  - nova tentativa com backoff só em 429, 5xx e timeout, respeitando `Retry-After`.
- **O que o Financeiro chama:**

| Para quê | Rota no Connect | Escopo |
|---|---|---|
| Projetos, prazo, valor por entrevista | `GET /integrations/v1/projects` | `projects:read` |
| Orçamento, lançado, pago, disponível | `GET /integrations/v1/projects/{id}/budget` | `projects:read` |
| Supervisão do projeto, para a Conferência do Connect (08/12) | `GET /integrations/v1/projects/{id}` | `projects:read` |
| Itens a pagar | `GET /integrations/v1/payables` | `payables:read` |
| Nome e chave mascarada | `GET /integrations/v1/interviewers?ids=` | `interviewers:read` |
| Chave completa (só para a planilha) | `POST /integrations/v1/interviewers/payment-data` | `interviewers:pix:read` |
| De quem é a chave do comprovante | `POST /integrations/v1/pix-key-matches` | `pix:match` |
| Pedir a baixa / consultar | `POST /integrations/v1/payments`, `GET /payments/{ref}` | `payments:write` |
| Desfazer a baixa (fase 4, 07/12) | `POST /integrations/v1/payments/{ref}/reversal` | `payments:write` |
| Recuperar eventos perdidos | `GET /integrations/v1/events?after=` | `events:read` |

- **Recebimento de eventos:** `POST /integrations/v1/connect-events`.
  - Confere a assinatura `X-Signature` (HMAC de `timestamp.corpo`) e a janela de 5 min.
  - Deduplica por `X-Event-Id` em `inbound_events`.
  - Responde 204 rápido e processa numa fila própria.
  - **O evento é só um aviso:** o Financeiro relê o recurso na API.
- **Efeito de cada evento:**

| Evento | Efeito no Financeiro |
|---|---|
| `interviews.launched` | relê os itens, cria no espelho, cria ou atualiza o **lançamento agrupado** do projeto × data de pagamento em Contas a pagar e dispara `payment_pending` |
| `interviews.changed` (`removed`, `amount_changed`, `status_changed`) | relê; item removido vira `cancelado`; se estava numa planilha gerada, avisa |
| `project.changed` | relê o projeto (prazo muda a previsão) |
| `project.budget.changed` | relê o orçamento para o resumo |
| `interviewer.pix_changed` | marca as planilhas geradas antes da troca ("chave alterada") |
| `payment.applied` / `payment.reversed` | confirma a baixa local (`aplicada`) ou registra a reversão; o Connect avisa o entrevistador ("pagamento realizado") |

- **O que a reunião de 21/10 acrescenta (a entrar no contrato, N4):**
  - itens do orçamento com data (leitura);
  - modelo fiscal (NF ou RPA) e status da NF do entrevistador (leitura). **O arquivo da NF não passa por aqui**: fica no Connect (D8);
  - **consumo do orçamento por item** (`items[].spent`), que o coordenador lança no Connect e o **Financeiro lê** (E3): só valores, sem descrição nem autor;
  - prazo de pagamento do projeto, definido pelo supervisor (D9).
- **Sincronização de segurança:**
  - feed `GET /events?after=<maior seq>` a cada 5 min e no início do dia;
  - **conferência diária** por projeto com item a pagar ou baixa nos últimos 30 dias: o espelho é comparado com `GET /payables` (contagem e soma por status).
- **Tela "Divergências da integração":**
  - eventos com falha;
  - baixas recusadas;
  - baixas aplicadas aqui e não pagas no Connect;
  - diferenças da conferência diária;
  - itens removidos que estavam numa planilha.

## Regras

1. O Financeiro nunca recebe `DATABASE_URL`, credencial de MinIO nem segredo de hash do Connect.
2. O espelho guarda só ids, valores, datas e status. A chave Pix nunca vai para o banco do Financeiro. O **nome de exibição** da pessoa só fica na linha da conta "Do Connect" em Contas a pagar (`payable_items.name`, como nas contas importadas da planilha; folha do Connect, 03/12, [inventário](../architecture/seguranca/inventario-de-dados.md)); o espelho continua sem nome.
3. Cada chamada vira uma linha em `integration_call_logs` (fase 5, 07/12): cada tentativa do Financeiro ao Connect e cada aviso do webhook, com direção, método, rota sem ids, HTTP ou tipo da falha, duração e `requestId`. **Sem corpo, parâmetros, token nem cabeçalhos**, e por até 90 dias (as leituras que deram certo, 7). O registro nunca derruba a chamada. O corpo de `payment-data` e de `pix-key-matches` nunca é logado.
4. Evento mais velho que o estado já aplicado (`connectUpdatedAt`) é ignorado.
5. Diferença encontrada na conferência **nunca corrige pagamento sozinha**: vira linha em Divergências.
6. Toda escrita leva `Idempotency-Key`, gerada **antes** da primeira tentativa e guardada junto do pedido.
7. Dinheiro como string decimal (`"40.00"`), convertido para `Decimal`. Campo desconhecido no JSON é ignorado (contrato aditivo no `v1`).
8. Os exemplos JSON do contrato ficam em `contract/v1/` e são validados nos testes contra os schemas Pydantic do Financeiro.
9. Em produção, só HTTPS, menos na rede Docker interna do Connect (`http://connect-prod-api:8000` e `http://connect-dev-api:8000`), onde o tráfego não sai da máquina.

## Casos negados

Quando o Financeiro recebe eventos:

| Situação | HTTP | `detail` |
|---|---|---|
| Assinatura ausente ou errada, ou `CONNECT_WEBHOOK_SECRET` vazio | 401 | Assinatura inválida |
| Timestamp fora da janela de 5 min | 401 | Evento fora da janela de tempo |
| Evento já recebido (mesmo `eventId`, pelo webhook ou pelo feed) | 204 | (nada é processado de novo) |
| Corpo fora do contrato | 422 | O evento não segue o contrato do P+ Connect |
| Corpo acima de 64 KiB | 413 | Pedido grande demais (o feed traz o mesmo aviso) |

Quando alguém desfaz uma baixa pela tela (`POST /finance/payments/{ref}/reversal`, fase 4), na ordem em que a rota confere:

| Situação | HTTP | `detail` |
|---|---|---|
| Sem login | 401 | (padrão do login) |
| Quem não é admin nem super admin | 403 | Só um administrador desfaz uma baixa |
| Quem vê só algumas empresas | 403 | Os comprovantes do Connect precisam de acesso a todas as empresas. Fale com o administrador |
| Escrita no Connect travada (antes da virada) | 409 | Desfazer baixa pelo P+ Connect ainda não está ligado: liga no dia da virada, junto com a baixa. Nada foi desfeito. |
| Sem autenticador cadastrado (mesmo entrando pelo Google) | 403 | Para isso, cadastre o autenticador: ele pede o código de novo a cada vez |
| Referência que não é baixa nossa | 404 | Baixa não encontrada |
| Baixa que o Connect não aplicou | 409 | Só uma baixa que o Connect já aplicou pode ser desfeita |
| Já há pedido aberto para essa baixa | 409 | Já existe um pedido para desfazer essa baixa |
| Mês fechado no dia do Pix ou no dia da volta | 409 | (a mensagem do fechamento, com o mês) |
| Sem o que aconteceu | 422 | Conte em poucas palavras o que aconteceu |
| Observação com CPF, CNPJ, e-mail, telefone ou chave aleatória | 422 | A observação vai para o Connect: tire dela CPF, CNPJ, e-mail, telefone e chave Pix |
| Observação com mais de 255 caracteres | 422 | A observação pode ter até 255 caracteres |
| Pix devolvido sem o dia | 422 | Informe o dia em que o dinheiro voltou |
| Dia antes do Pix ou depois de hoje | 422 | A data precisa estar entre o dia do Pix e hoje |
| Código do autenticador errado (só depois de tudo acima) | 422 | (a mensagem do código) |
| Estornar ou Pix devolvido à mão numa baixa que o Connect aplicou ou ainda pode aplicar | 409 | Essa baixa foi dada no P+ Connect: use Desfazer baixa, que desfaz lá e aqui |

## Critérios de aceite

- [ ] Um lançamento no Connect chega ao espelho pelo webhook; com o webhook derrubado, chega pelo feed em até 5 min. (Coberto com o Connect simulado em `test_connect_events.py` desde 03/12; falta conferir com o Connect local.)
- [x] Repetir o mesmo evento assinado devolve 204 e não processa de novo.
- [x] Um evento com assinatura errada, ou de 10 min atrás, devolve 401.
- [ ] Um pedido de baixa com timeout é conferido em `GET /payments/{ref}` e, se preciso, reenviado com o mesmo `Idempotency-Key`, sem pagar duas vezes.
- [x] Uma diferença forjada entre o espelho e `GET /payables` aparece em Divergências no dia seguinte (`test_connect_reconcile.py`).
- [x] **Fase 4:** o admin desfaz uma baixa aplicada; o Connect recebe um pedido só, com `fin-rev-NNNNNN`; aqui a baixa vira estorno ou Pix devolvido e as entrevistas voltam para a fila (`test_undo_payment.py`, `e2e/desfazer-baixa.spec.ts`).
- [x] **Fase 4:** timeout, "em andamento" (409 `idempotency_conflict`) e recusa que o Connect desfaz depois não deixam a baixa desfeita lá e valendo aqui; o dado errado não gasta o código; o Pix devolvido pelo banco não paga de novo; o mês fechado lança o estorno ao reabrir.
- [x] **Fase 5:** cada tentativa ao Connect e cada aviso do webhook viram uma linha em `integration_call_logs`, sem corpo, parâmetros nem ids na rota; a falha do registro não derruba a chamada; o registro de mais de 90 dias sai sozinho; `make chamadas-connect` resume as últimas horas (`test_integration_calls.py`).
- [ ] Os testes usam o Connect simulado (`httpx.MockTransport`/`respx`); um teste de fumaça com os dois `docker compose` vai do lançamento ao "Pago em".

## Onde está no código

- Destino: `backend/services/connect_client.py`, `backend/services/connect_sync.py`, `backend/services/outbox.py`, `backend/models/outbox_event.py`
- Eventos (fase 2, 03/12): o webhook em `backend/api/connect_events.py`; guardar o aviso, a rodada que relê o Connect e o feed em `backend/services/connect_events.py`; a conferência diária em `backend/services/connect_reconcile.py`; as tabelas em `backend/models/connect_event.py` e `connect_reconciliation.py`; as rodadas em `backend/core/dispatcher.py`. Divergências em `backend/services/confirmation.py` (`divergences`, `resolve_divergence`)
- Registro das chamadas (fase 5, 07/12): `backend/models/integration_call_log.py`, `backend/services/integration_calls.py` (gravação, limpeza, resumo), o `on_call` de `backend/services/connect_http.py`, o webhook em `backend/api/connect_events.py` e o resumo em `backend/scripts/connect_calls.py` (`make chamadas-connect`). Roteiro da virada: [operations/virada-do-connect.md](../operations/virada-do-connect.md).
- Contrato: `contract/v1/*.json`
- Testes: `backend/tests/test_connect_client.py`, `test_connect_events.py`, `test_connect_reconcile.py`, `test_connect_sync.py`, `test_contract_v1.py`
- Lado do Connect: lista de tarefas em [handoff/07 §7](../handoff/07-integracao-com-o-connect.md)
- Cliente HTTP real (já com baixa, consulta de baixa, chave completa, casamento de chave, feed e cancelamento): `backend/services/connect_http.py` e `connect_gateway.py`. Conferência contra o dev: `backend/services/connect_check.py` e `backend/scripts/connect_dev_check.py` ([como rodar](../operations/testar-com-o-connect-dev.md)).

## Ajustes

- 2026-12-04 (**fase 3: cópia nova do contrato e planilha de pagamento**): a cópia do contrato foi para o commit `939a6edf` do Connect (rotas novas: detalhe do projeto e folha do projeto com e sem chave). A **folha com chave** (`POST /projects/{id}/payment-sheet/with-pix`, 4.11) é usada pela planilha de pagamento da conta Do Connect ([pagamentos-a-pagar](pagamentos-a-pagar.md), Ajustes de 04/12): só as pessoas da conta, em partes de 200, `purpose=payment_sheet`, em nome de quem baixou; **não repete sozinha** e fica **travada até a virada**, como `payment-data`. O 429 de um pedido que não se repete vira "Limite diário de consultas de chave Pix atingido". O detalhe do projeto ainda não é lido. Os avisos da fase 3 deixam de ser ignorados:
  - `interviewer.fiscal_changed` **com projeto** relê na hora a situação da nota na folha do projeto (com a folha ligada); **sem projeto** (a pessoa escolheu NF ou RPA), chega como ignorado e fica para a leitura completa do dia, que relê a nota de todos;
  - `interviewer.pix_changed` guarda o id da pessoa (`inbound_events.connect_interviewer_id`, até o expurgo) e deixa a planilha desatualizada na conta Do Connect aberta com a pessoa sem baixa e a planilha baixada antes da troca ([pagamentos-a-pagar](pagamentos-a-pagar.md)); a folha faz o mesmo quando o valor, as pessoas ou a situação da conta mudam depois da planilha;
  - o orçamento no relatório do projeto espera a Q40: o `budget` de `GET /projects` é o teto das entrevistas, e o total e o saldo vêm de `/budget` ([relatorios-e-analises](relatorios-e-analises.md));
  - **diária e bonificação** (`kind: daily`) já entram no valor a pagar; nenhuma tela lista item por item, então a etiqueta "Diária" fica para quando uma listar (pendência registrada no roadmap).
- 2026-12-04 (**revisão da entrega da fase 2 e dos projetos sem empresa**):
  - **Só o projeto pronto é lido:** a folha e a conferência diária leem só o projeto com unidade e centro de custo e não encerrado. Desde 04/12 todo projeto do Connect entra em Cadastros (cerca de 1.400 em produção), e ler todos a cada rodada passaria do limite de chamadas do Connect (600/min), deixando a leitura completa sem nunca fechar. O projeto que fica pronto é lido inteiro na rodada seguinte, com os adiantamentos, mesmo com o feed ligado.
  - **A folha não rodou, a conferência não roda:** sem `CONNECT_PAYROLL_FROM` ou sem o plano de contas 006.047, o espelho não foi relido e não se confere.
  - **Aviso de baixa:** o `payment.applied` (ou `payment.reversed`) de um pedido que esperava resposta só consulta `GET /payments/{ref}` e aplica; o envio continua só com o despachante. Dois POST juntos com a mesma chave podiam voltar recusados e abrir uma divergência falsa.
  - **Duas leituras de adiantamentos ao mesmo tempo:** a lista de `/advances` só dá como apagado o que foi gravado no espelho antes de ela ser pedida; o que uma leitura mais nova gravou depois fica.
  - **Webhook só pela rede interna:** pelo endereço público da API, `/integrations/*` responde 404 (os dois Caddyfiles, como o plano da fase 2 pedia). O Connect chama o webhook pela rede Docker (`financeiro-*-api:8000`), que não passa pelo Caddy; a rota não tem limite de tentativas e não precisa ficar aberta para fora.
  - **Avisos:** o expurgo dos 35 dias roda também na rodada dos avisos (só com o webhook, sem o feed, a tabela não era limpa); o `eventId` é comparado do jeito que é guardado (64 caracteres); assinatura com caractere fora do ASCII dá 401, não 500.
  - **Diferença resolvida que continua:** marcar como resolvida só registra. Se a diferença continua no dia seguinte, a conferência abre uma linha nova (a janela de resolver avisa). A baixa desfeita no Connect aparece na conferência enquanto o projeto tiver item a pagar ou baixa nos últimos 30 dias; fora disso, só com a fase 4 (desfazer baixa pela tela).
- 2026-12-04 (**sem a empresa do projeto**, [ADR 0031, atualização de 04/12](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)): o Connect tirou o `company` de `GET /projects` e de `project.changed` (commit `fa6a2943`, PR #197 de lá). A cópia do contrato foi acertada à mão, o `make conferir-connect` não conta mais projetos por empresa e todo projeto do Connect entra em Cadastros sem empresa. A leitura completa "quando uma empresa é ligada" (Ajuste de 02/12) deixou de existir; continua a de uma vez por dia e na subida.
- 2026-12-02 (**revisão dos projetos do Connect**):
  - **Busca:** lê tudo uma vez por dia e na subida da API, e lê tudo de novo quando uma empresa é ligada ao Connect. Assim o projeto que ficou de fora entra quando a causa some.
  - **Valores maiores que a coluna** são cortados e não param a busca.
  - **Avisos:** o Connect fora do ar e duas atualizações ao mesmo tempo geram só um aviso no log.
  - **Rota de Cadastros:** `/finance/connect/projects/sync` pede a tela Cadastros liberada.
  - **Recusas:** duas atualizações ao mesmo tempo respondem 409 "Outra atualização dos projetos acabou de rodar: tente de novo"; quem tem Cadastros bloqueado recebe 403.
- 2026-12-01 (**plano da integração e conexão de produção só leitura**, [registro](../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md), [ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)): (a) o contrato passa a ser o do Connect, copiado em `backend/tests/contract/v1/` (51 exemplos) e conferido por teste: arquivo sem modelo, campo que não lemos, código de erro ou tipo de evento novo fazem o teste falhar; (b) o cliente lê toda resposta pelos modelos do contrato; fora do contrato numa leitura é "fora do ar", numa escrita é "não sei se aplicou", e o valor recebido nunca vai para o log; (c) token renovado 60 s antes e `X-Request-Id` em toda chamada; (d) a baixa já manda `advanceIds` (vazio até a fase 1) e entende os códigos `returned`, `already_returned` e `not_reversible`; (e) **escrita travada até a virada** (`CONNECT_WRITES_ENABLED=false`): baixa, cancelamento e chave completa nem saem do Financeiro, e **Confirmar baixa** de PDF do Connect responde 409 "A baixa pelo P+ Connect ainda não está ligada" antes de gravar qualquer coisa; (f) em produção, `http://` só para a rede interna do Connect (`connect-prod-api`, `connect-dev-api`), pela rede `CONNECT_NETWORK` com o nome `CONNECT_ALIAS` (`deploy/compose.connect.yml`); (g) `make conferir-connect` lê o Connect configurado, só com escopos de leitura, confere o contrato e não grava nem mostra dado pessoal; (h) **a sincronização dos projetos só preenche o espelho dos comprovantes** (muda o Ajuste de 11/11): não cria nem renomeia projeto financeiro, e o botão sai de Cadastros, até a fase 6 trazer a empresa do projeto (**substituído à tarde por (k) e em 02/12 por (l)**); (j) da revisão: a conta de serviço fica só com os escopos de leitura até a virada, o cliente nasce com a escrita travada, o laço de envio não mexe nos pedidos com a trava, **Confirmar baixa** recusa antes do código do autenticador, chave lida com mais de 140 caracteres é "ninguém tem essa chave" sem sair daqui, e a recusa guarda o `X-Request-Id`; (l) **02/12**: o espelho guarda tudo o que `GET /projects` manda do projeto; o projeto do Connect em Cadastros não se altera no Financeiro (número, nome e situação acompanham o Connect, a empresa fica a da criação, e não se exclui) e o financeiro completa cliente, unidade e centro de custo; o Financeiro não escreve nada no Connect; (k) **tarde, fase 6 parte 1 antecipada**: `GET /projects` lido com `company` e `updatedAt`; o projeto de empresa ligada (`companies.connectCompany`) entra em Cadastros (`projects.connect_project_id`), e a busca periódica `GET /projects?updatedSince=` (`CONNECT_PROJECTS_SYNC_SECONDS`) supre a falta de evento na criação de projeto no Connect; (i) Q4, Q63 e Q66 decididas pelos docs do Connect, e o Ajuste de 21/10 (cancelamento só depois da Q4) fica superado. Ordem do que falta: as fases 0 a 6 do plano do Connect; o lançamento do Connect virar conta a pagar e a planilha com a chave completa são condição da virada ([próximos passos](../planning/proximos-passos.md)).
- 2026-11-12: o cliente HTTP passa a cobrir as escritas do contrato. Toda escrita leva `Idempotency-Key` (na baixa, a própria `paymentRef`) e **não tem nova tentativa automática**: se a resposta se perde (tempo esgotado ou 500, 502 ou 504), o resultado é "não sei se aplicou" e o Financeiro consulta `GET /payments/{ref}` antes de repetir. Só leitura (e as consultas por POST, que não gravam) tenta de novo, em 429, 5xx e falha de rede, respeitando o `Retry-After`. Erro 4xx do Connect vira recusa com o `code` do contrato, e nada é marcado como pago no Financeiro.

- 2026-10-21: NF fica no Connect e só o status chega aqui; o Financeiro passa a fornecer o consumo do orçamento ao Connect ([decisões do PO após a reunião de 21/10](../transcricoes/2026-10-21-decisoes-pos-reuniao.md)).

- 2026-10-21: o cancelamento de baixa (`POST /payments/{ref}/reversal`) não entra até o PO decidir (pergunta aberta Q4).
- 2026-10-23: o Connect passa a expor, em `GET /integrations/v1/projects/{id}/budget`, os campos `budgetTotal` e `items[]` (`itemId`, `name`, `kind`, `amount`, `expectedPaymentDate`, `spent`). O **gasto dos itens que não são entrevista é lançado no Connect** pelo coordenador; o Financeiro só lê o total gasto por item, sem descrição nem autor. Isso **inverte** a D5 de 21/10 (antes o Financeiro fornecia o consumo). Mudança aditiva no `v1`. O `updatedAt` do projeto avança a cada gasto, estorno ou troca de itens ([decisões do PO](../transcricoes/2026-10-23-respostas-do-financeiro-e-decisoes-do-po.md), E3).
- 2026-11-03: o evento `interviews.launched` agora também cria ou atualiza o **lançamento agrupado em Contas a pagar** (um por projeto × data de pagamento), que é o ponto de entrada do pagamento; a baixa continua pedida ao Connect, que avisa o entrevistador ([kickoff com o financeiro](../transcricoes/2026-11-03-kickoff-com-o-financeiro.md), K1, K2). O Connect **não** tem respondentes: o incentivo entra por planilha importada no Financeiro (K5; futuro: respondentes no Connect).
- 2026-11-06: **cliente HTTP do Financeiro** (`backend/services/connect_http.py`) para o que o Connect **já entrega**: token de serviço (`POST /oauth/token`, client_credentials, sem pedir escopo: o Connect dá os da conta), `GET /projects`, `GET /payables` (uma chamada por pessoa, seguindo o cursor até o fim) e `GET /interviewers`. Token guardado até 30 s antes de vencer; um 401 renova o token uma vez; 429, 5xx e falha de rede repetem até 3 vezes, esperando o `Retry-After` (no máximo 5 s) e só em leitura; timeout de 10 s em toda chamada; em produção só HTTPS; segredo e corpo da resposta nunca vão para o log. `pix-key-matches` e `payments` continuam "fora do ar" no cliente até o Connect entregar (entregas 1 e 2): sem elas, enviar um PDF responde 503 e nenhuma baixa é feita no escuro. Liga com `CONNECT_BASE_URL`, `CONNECT_CLIENT_ID` e `CONNECT_CLIENT_SECRET` no `backend/.env`.

- 2026-11-11 (**superado em 01/12**: até a fase 6, a sincronização só preenche o espelho e o botão sai de Cadastros): `POST /finance/connect/sync` (o botão **Atualizar do Connect** em Cadastros → Projetos) agora também cria ou atualiza o **projeto de Contas a pagar** (`projects`), com código igual ao ID do Connect, além do espelho dos comprovantes (`project_refs`). O Financeiro **ainda não lê** `GET /projects/{id}/budget` nem a situação do projeto: orçamento e saldo do relatório do projeto ficam em branco até lá (Q40). Piloto com um projeto do Connect.
- 2026-11-13 (**correções da revisão do cliente**): (a) uma resposta 200 que **não é JSON ou não tem o campo do contrato** (HTML de um proxy, por exemplo) não escapa mais como erro 500: numa **escrita** vira `ConnectBadAnswer` (um `ConnectTimeout`: a baixa pode ter sido aplicada, confira com `GET /payments/{ref}`) e numa **leitura**, `ConnectUnavailable`; (b) o `Retry-After` em data HTTP vira a espera padrão, e um cursor que nunca acaba para em 1.000 páginas; (c) **`payment-data` nunca repete sozinha**: cada acesso à chave completa entra na trilha da pessoa no Connect e gasta o teto diário, mesmo sem gravar nada (só `pix-key-matches` é consulta que repete como a leitura); (d) `reverse_payment` (cancelar baixa) existe no cliente **só para o roteiro de teste do dev** desfazer a baixa de teste: nenhuma tela o chama, e a regra 8 de entregas-do-connect continua valendo (Q4). **Para o João:** o `handoff/07` §6 fala em 409 com `Retry-After` para "primeira chamada ainda em andamento", e o guia do dev só cita `idempotency_conflict` para corpo diferente; hoje o cliente trata todo 409 como recusa final. Confirmar se o Connect devolve esse 409 de "em andamento" e, se sim, o cliente deve tratá-lo como "não sei".
- 2026-11-23 (**adiantamento**, [relatório do Connect](RELATORIO_ADIANTAMENTO_FINANCEIRO.md)): o Connect passou a mandar em `GET /payables` o `advanceCovered` (a parte da entrevista que o adiantamento já pagou), o `payableAmount` e o status `covered` (o adiantamento pagou inteira), e a recusar a baixa com `covered_by_advance` e `exceeds_net_payable`. O Financeiro guarda no espelho só a parte dele (`amount − advanceCovered`), e por isso a conciliação do comprovante e a baixa somam o valor líquido, como a planilha que já sai descontada. `covered` vira a situação `adiantamento`, que nunca vai para pagamento; status desconhecido continua sendo "não pagar". As duas recusas novas viram divergência para uma pessoa olhar. Connect sem o campo novo: nada coberto, como antes. Ainda não usado: `GET /projects/{id}/balances` (mostrar o adiantamento e o saldo negativo na tela de pagamento) e o campo `advanced` do `/budget`; como o Financeiro registra o adiantamento é a Q63.
- 2026-12-03 (**folha do Connect em Contas a pagar**, [registro](../transcricoes/2026-12-03-folha-do-connect-e-detalhes-da-baixa.md)): o lançamento do Connect virar conta a pagar foi antecipado (era condição da virada no [ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)). Só leitura, com os escopos de hoje:
  - `GET /payables?projectId=<id>&updatedSince=<maior updatedAt do espelho − 5 min>`, sem filtro de situação (a devolvida e a removida precisam tirar valor da conta); uma vez por dia, sem `updatedSince`. Item que o espelho já tem com o mesmo `updatedAt` é ignorado, para a margem não refazer a conta a cada rodada;
  - `GET /interviewers?ids=` (nome de exibição) e `GET /projects/<id>/fiscal-status` (modelo fiscal e situação da nota), só quando entra pessoa nova numa conta do projeto, e uma vez por dia para todas;
  - os itens também enchem o espelho `connect_payable_items`, que a baixa pelo PDF já usa;
  - toda leitura vem antes de qualquer gravação, sem transação aberta durante as chamadas, e o Connect fora do ar não grava nada;
  - shortcut: uma chamada `GET /payables` por projeto ligado a cada rodada; quando houver muitos projetos, passar a uma chamada só com `updatedSince` e sem `projectId`.
  - Só entra o que foi lançado a partir de `CONNECT_PAYROLL_FROM`; sem ela, a folha não roda. A regra da conta está no [spec de Contas a pagar](contas-a-pagar.md#ajustes) (Ajuste de 03/12).
- 2026-12-03 (**fase 1: adiantamento na baixa**, Q63, [registro](../transcricoes/2026-12-03-fase-1-adiantamento-na-baixa.md)): só leitura, com os escopos de hoje.
  - `GET /projects/{id}/advances` enche o espelho `connect_payable_items` com os adiantamentos (`kind = adiantamento`, chave `connect_advance_id`), com as mesmas regras das entrevistas: a leitura mais velha não desfaz a mais nova, o que já foi pago aqui continua pago e situação desconhecida vira "não pagar". `to_pay` é a pagar e `paid` é pago.
  - Lido junto com `/payables` ao **Confirmar baixa** (só das pessoas do envio) e a cada rodada da folha do Connect, para a linha "Adiantamento" da conta. A lista vem inteira: o adiantamento a pagar que sumiu dela foi apagado no Connect e deixa de ser pago aqui, a não ser que já esteja reservado a um Pix. Shortcut: a folha lê todos os adiantamentos do projeto a cada rodada; quando houver muitos projetos, passar a ler só o que mudou (evento `advances.changed`, fase 2).
  - `GET /projects/{id}/balances` é lido toda vez que a conferência do PDF é carregada (ao abrir, ao descartar ou restaurar um comprovante), para o quadro "Saldo no Connect", só com as pessoas do envio. Sem `totalToPay` (Connect antigo), o total é `netPayable + advanceToPay`. Fora do ar, o quadro diz que o saldo não está disponível e a conferência continua.
  - A baixa passa a mandar `advanceIds` de verdade. O contrato não muda: o time do Connect não precisa fazer nada.
- 2026-12-03 (**fase 2: eventos, feed e conferência diária**, [ADR 0032](../architecture/adr/0032-eventos-do-connect-aviso-guardado-e-conferencia-em-divergencias.md)):
  - **Webhook** `POST /integrations/v1/connect-events`: a assinatura é conferida sobre os bytes brutos, antes de ler o JSON; a janela é de 5 minutos para trás ou para a frente. Sem `CONNECT_WEBHOOK_SECRET`, todo aviso dá 401. A deduplicação usa o `eventId` do **corpo assinado**, que é o mesmo do `X-Event-Id` (cabeçalho fora da assinatura) e do feed. Tipo desconhecido ou versão diferente de 1: 204, guardado como ignorado (o `v1` só cresce). Tipo conhecido sem um campo do contrato: 422. Corpo acima de 64 KiB: 413 antes de ler.
  - **O que se guarda** (`inbound_events`): tipo, `seq`, data, o projeto do Connect ou o `paymentRef` a reler e por onde chegou. O resto do `data` (pessoa, entrevistas, valores) não é guardado. Apagado 35 dias depois de tratado (o Connect guarda 30 dias e reenvia por até cerca de 17 h).
  - **A rodada** (a cada 5 s, dentro da API) junta os avisos e relê cada projeto uma vez só. `interviews.*` e `advances.changed` releem a folha do projeto (itens, adiantamentos e a conta Do Connect), com a folha ligada; com ela desligada são ignorados, e a baixa relê o Connect ao confirmar. `project.changed` e `project.budget.changed` releem os projetos que mudaram. `payment.applied` e `payment.reversed` confirmam o pedido de baixa que esperava resposta e releem a folha do projeto da baixa. `interviewer.pix_changed` e `interviewer.fiscal_changed` são ignorados até a fase 3. O Connect fora do ar deixa o aviso esperando a próxima rodada.
  - **Feed** a cada `CONNECT_FEED_SECONDS` (300 no servidor) e na subida, com cursor próprio (`connect_feed_cursor`), até 20 páginas de 500 por rodada. O que chegou pelo webhook não move o cursor. Leitura completa quando `oldestAvailableSeq > cursor + 1`, porque o `seq` pode ter lacuna e só o menor guardado acima do esperado prova que algo sumiu; o cursor pula para `oldestAvailableSeq − 1`. A "conferência completa" do guia é a leitura completa que a API já faz uma vez por dia (projetos e folha, todos os itens), adiantada.
  - **Com o feed ligado**, a folha periódica deixa de reler o `/advances` de todo projeto a cada rodada: o adiantamento chega pelo `advances.changed` (ou pelo feed em até 5 min) e pela leitura completa do dia. A lista que não foi lida não apaga adiantamento do espelho. Sem o feed, nada muda.
  - **Conferência diária**, logo depois da leitura completa da folha: para cada projeto **ligado a Cadastros e pronto para a folha** (unidade, centro de custo, não encerrado) com item a pagar ou baixa nos últimos 30 dias, conta e soma por situação o espelho × `GET /payables` (todas as situações, a parte do Financeiro) e × `/advances`. A diferença vira linha em **Divergências** ("Conferência de 03/12/2026: entrevistas a pagar: aqui 1 (R$ 40,00), no Connect 2 (R$ 80,00)…"), uma aberta por projeto, atualizada nos dias seguintes com "Diferença vista desde". Ficam de fora o que mudou no Connect nos últimos 10 minutos (o aviso pode não ter chegado) e o adiantamento apagado no Connect. O projeto não ligado fica fora: o espelho dele só tem quem passou nos comprovantes (Q81). A diferença que some não fecha a linha sozinha (Q80). **Marcar como resolvida** só registra o que foi feito, sem CPF nem chave Pix.
  - `payment.reversed` antes da fase 4: a baixa desfeita no Connect continua paga no espelho (a regra do "já pago aqui" do espelho) e aparece na conferência do dia seguinte, para uma pessoa olhar, se o projeto estiver nela (pronto para a folha, com item a pagar ou baixa nos últimos 30 dias). Desde a fase 4 (07/12), o aviso de uma baixa que **nós pedimos para desfazer** aplica o pedido aqui (Ajuste de 07/12); a desfeita por outro caminho continua indo para a conferência.
- 2026-12-07 (**fase 4: desfazer baixa pela tela**, Q4 decidida em 01/12; quem pode é a Q71, da Vivi): o cliente passa a chamar `POST /payments/{ref}/reversal` pela tela. Substitui o item (d) do Ajuste de 13/11 (só o roteiro de teste chamava).
  - **Quem:** regra provisória até a Q71: **só admin** (e super admin), com o **código do autenticador** a cada vez; sem autenticador, recusa (403) mesmo para quem entrou pelo Google. **Sem segunda aprovação**: `approvedByUserId` não vai.
  - **O pedido:** tabela `payment_reversals`, um por pedido, com a chave `fin-rev-NNNNNN` como `Idempotency-Key`, o motivo (`bank_reversal` = "O banco devolveu o Pix"; `wrong_match` = "Baixa na pessoa ou nas entrevistas erradas"), a observação (obrigatória, até 255 caracteres, recusada com CPF ou cara de chave Pix: ela vai para o Connect), o dia (`reversedOn`: o dia em que o dinheiro voltou no `bank_reversal`, entre o Pix e hoje; hoje no `wrong_match`) e quem pediu. Estados `pendente_envio → enviada → aplicada | recusada`, como o pedido de baixa. Um pedido aberto por baixa; o recusado pode ser pedido de novo.
  - **Antes de gastar o código:** a rota confere a escrita ligada (409 antes de tudo, como a baixa), o autenticador cadastrado, a baixa (404 "Baixa não encontrada"; 409 se o Connect não a aplicou ou se já há pedido aberto) e os dados (422). Só então o código é conferido e gasto.
  - **Envio:** fora da transação, como a baixa. Timeout: consulta `GET /payments/{ref}`; se ela diz `reversed`, aplica; se não, manda de novo com a mesma chave. `not_reversible` de um pedido nosso: consulta e aplica se já está desfeita. Recusa: `recusada`, com aviso à equipe, e a baixa continua. Connect fora: `pendente_envio`, e o despachante manda de novo. O aviso `payment.reversed` aplica o pedido que esperava resposta.
  - **Efeitos aqui, uma vez só:** o pedido de baixa fica `desfeita` e a reserva das entrevistas ganha `reversedAt` (as entrevistas voltam a `a_pagar` no espelho e para a fila). Na conta Do Connect, a baixa vira **estorno** no `wrong_match` e **Pix devolvido** no `bank_reversal`, no dia mandado ao Connect, e a pessoa volta a "a pagar" na conta.
  - **O ID do Pix:** no `wrong_match` o comprovante fica `desfeito` e o **ID fica livre** (o mesmo Pix pode pagar a pessoa certa; o Connect também libera o `e2eId` da baixa desfeita, `_e2e_in_use` só conta `applied`). No `bank_reversal` o comprovante fica **`devolvido`** e o ID **continua usado**: o dinheiro voltou, e o mesmo comprovante enviado de novo sai como repetido.
  - **Mês fechado:** a rota recusa antes, como o estorno. Se o mês fechar entre o pedido e a resposta, o Connect já desfez: o pedido fica aplicado com `periodo_fechado`, a equipe recebe um aviso, a aba Baixas mostra "ao reabrir o mês, o estorno é lançado sozinho", e **reabrir o mês lança o estorno** (também a cada rodada do despachante).
  - **Resposta incerta:** antes de gravar uma recusa, o Financeiro consulta `GET /payments/{ref}`. O 409 `idempotency_conflict` com a mesma chave é o **mesmo pedido em andamento** lá: fica `enviada` e a rodada confere de novo (depois de 5 seguidos, vira recusa). O despachante só reenvia o pedido `enviada` depois de 2 min, e a rota e o despachante nunca mandam o mesmo pedido juntos (trava). O aviso `payment.reversed` aplica até o pedido que ficou `recusada`: o Connect é quem diz se desfez.
  - **Respostas da rota:** `aplicada`, `pendente_envio`/`enviada` (esperando o Connect), `recusada` (com o motivo) e `periodo_fechado`. A tela só mostra verde na `aplicada`.
  - **Estornar e Pix devolvido** saem da baixa que o Connect **aplicou ou ainda pode aplicar** (o estorno daqui deixaria a entrevista paga lá: 409 "Essa baixa foi dada no P+ Connect: use Desfazer baixa, que desfaz lá e aqui"). A baixa que o Connect **recusou** se estorna aqui como antes; o que fazer com a reserva dela continua na Q70.
- 2026-12-07 (**fase 5: registro das chamadas e roteiro da virada**): a tabela `integration_call_logs` (regra 3) passa a existir.
  - **O que entra:** uma linha por tentativa do Financeiro ao Connect, inclusive o token e a repetida depois do 401, e uma por aviso que chega à rota do webhook, aceito ou recusado. Ficam a direção (`saida`/`entrada`), o método, a rota no modelo, o HTTP (ou, sem resposta, o tipo da falha), a duração, o `requestId` e a tentativa.
  - **O tipo da falha sem resposta:** `sem_conexao` só quando nem chegou a conectar (o pedido não saiu); `tempo_esgotado` quando conectou e a resposta não veio; `erro_de_rede` quando a conexão caiu no meio. Nos dois últimos, um POST **pode ter sido aplicado** no Connect: a baixa e o desfazer baixa conferem com `GET /payments/{ref}` antes de mandar de novo.
  - **O que não entra:** o aviso recusado **antes da rota**, por tamanho (413, acima de 64 KiB) ou por excesso (429, acima de 600 por minuto). Gravar cada recusa numa enxurrada multiplicaria a escrita no banco. O Connect repete o 429 mais tarde; o 413 ele marca como falha e avisa a equipe dele. Nos dois casos, o feed recupera o aviso em até 5 minutos.
  - **Sem ids na rota:** todo trecho do caminho fora da lista dos trechos do contrato vira `{id}` (`/payments/{id}/reversal`). Assim nem um `paymentRef` nem um texto inesperado vai para a tabela. A query não entra.
  - **`requestId`:** na saída, o `X-Request-Id` que o Connect grava no log dele (para achar a mesma chamada lá); na entrada, o `eventId` do corpo **conferido**. O `X-Event-Id` do cabeçalho não é usado, e o aviso recusado (401, 422) fica sem id.
  - **Nunca derruba:** o cliente grava numa sessão própria (a chamada pode sair no meio da transação de quem pediu); se falhar, a chamada segue e só o tipo do erro vai para o log. O `make conferir-connect` não grava (ele só lê).
  - **Fila:** a tentativa da API vai para uma fila em memória, e uma thread só grava em lote (achado da revisão: gravar na hora usava uma segunda conexão do pool por chamada, e a renovação do token gravava com a trava presa). Com o banco fora do ar, o lote que a thread já tirou da fila se perde, com um aviso no log; fila cheia também. A limpeza roda numa transação à parte e, se falhar, não leva as linhas novas.
  - **Prazo:** as leituras que deram certo (`GET` abaixo de 400) saem em **7 dias**: a folha relê cada projeto a cada minuto, e elas seriam a maior parte da tabela (~1.440 × projetos por dia). O resto (escritas, falhas, avisos) fica **90 dias**. A limpeza roda na thread, de hora em hora, mesmo sem chamada. Por isso a tabela **não é auditoria append-only**: é registro operacional, fora da regra 7 de [acesso-e-auditoria](acesso-e-auditoria.md) (Ajuste de 07/12 lá).
  - **Resumo:** `make chamadas-connect [HORAS=24]` mostra, por rota e resposta, quantas chamadas, o tempo médio, a mais lenta e a última, mais o total com erro e as **10 últimas falhas com o Id** (`requestId` na saída, `eventId` na entrada), para o João achar a mesma chamada no log do Connect.
  - **Virada:** o roteiro do dia (o que conferir antes, a ordem de ligar, a primeira baixa real, como acompanhar e como voltar atrás) ficou em [operations/virada-do-connect.md](../operations/virada-do-connect.md). A ordem é: o Financeiro liga a escrita, faz uma baixa real, e só depois o João liga o `FINANCE_EXTERNAL_ENABLED`.
  - **O mesmo Pix com os dois ligados:** a baixa do Financeiro de entrevistas que o Connect já baixou volta `already_paid`; o mesmo ID de transação em outra baixa volta `duplicate_e2e`. Do lado de cá, as duas vão para **Divergências** (o que fazer com a reserva continua na Q70). Do lado de lá, o PDF de um Pix que o Financeiro já baixou aparece como **duplicado** na tela do Connect, e nada chega aqui.
  - **Escopos da virada:** `payments:write`, `interviewers:pix:read` e `pix:match`, além dos quatro de leitura. O `create_service_client.py scopes` do Connect **troca a lista inteira**, então o comando leva os sete. O `payables:return` não entra: não há devolução ao Connect (Q66, decisão de 04/12), e escopo que o Financeiro não usa não fica na conta.
- 2026-12-08 (**Conferência do Connect lê a equipe do projeto**, [contas-a-pagar](contas-a-pagar.md), Ajuste de 08/12): o Financeiro passa a ler o **detalhe do projeto** (`GET /projects/{id}`, contrato 4.1.2, escopo `projects:read`, que a conta já tem), e só a `team`: a coordenação e a supervisão, com quem é a responsável, para a conferência mostrar com quem falar. Substitui "o detalhe do projeto ainda não é lido" do Ajuste de 04/12 (fase 3).
  - Lido **na hora**, quando alguém abre um lançamento na conferência; os nomes ficam só em memória (`repr=False`), nunca são gravados nem vão para o log. Como os nomes das pessoas (`/interviewers`), que a conferência também lê na hora.
  - O projeto que o Connect não conhece mais (404) fica sem equipe, sem "fora do ar". A equipe é lida à parte: se só ela falhar (fora do contrato, sem resposta, recusa), a tela fica sem ela (`teamAvailable=false`) e a aprovação continua. Sem os nomes ou a situação da nota, a tela avisa e **aprovar** não passa: aprovar lê os dois de novo e, sem resposta, nada é aprovado (503); com a recusa do Connect (escopo, rota), 409 "fale com o administrador", que repetir não resolve.
  - Com a folha desligada (`CONNECT_PAYROLL_ENABLED=false`), a conferência também para: o espelho deixa de seguir o Connect, e nada do que ficou nele é aprovado.
  - **Nada é escrito no Connect** na conferência (Q66): a aprovação fica só aqui. Nenhuma chamada ao Connect acontece com transação aberta.
  - O simulado (`CONNECT_MODE=simulated`) devolve uma coordenação e duas pessoas na supervisão, com nomes de exemplo.
