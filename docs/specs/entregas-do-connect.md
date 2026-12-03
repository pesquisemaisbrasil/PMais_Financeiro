# Spec: Entregas do Connect para o Financeiro (cronograma da API `/integrations/v1`)

O que o Financeiro precisa que o **time do P+ Connect** entregue na API de integração, e em que ordem. É o pedido do **PF-6**, escrito para o João levar ao time do Connect: **pronto quando cada entrega tiver data e responsável no Connect**, compatível com a entrega de pagamento de entrevistadores.

O contrato completo (rotas, payloads, erros, eventos) é o `contrato-api.md` do Connect e os exemplos de `contract/v1/`, copiados em `backend/tests/contract/v1/` (desde 01/12/2026, [ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)); o lado do Financeiro, em [integracao-com-o-connect](integracao-com-o-connect.md). Se este spec e o contrato discordarem, vale o contrato. Este spec lista **só o que falta no Connect e a ordem**; o que a API já entrega (conferido no código do Connect em 05/11/2026) fica de fora.

## Comportamento

### Entregas pedidas ao Connect

A ordem segue o handoff/07 §7, ajustada ao que o Financeiro constrói primeiro. **Data** e **Responsável** são preenchidos pelo time do Connect.

| # | Entrega | Para que o Financeiro precisa | Data | Responsável |
|---|---|---|---|---|
| 1 | `POST /interviewers/payment-data` e `POST /pix-key-matches`, com `pii_access_logs` por conta de serviço e limite diário de chaves completas | Planilha de pagamento ao banco e conciliação do comprovante. A chave completa nunca é gravada no Financeiro | | |
| 2 | Baixa: `POST /payments` e `GET /payments/{ref}`, com `idempotency_keys` de 24 h, tudo ou nada, valor exato, erros `already_paid` e `amount_mismatch` | "Confirmar baixa" sem pagar duas vezes | | |
| 3 | Eventos: `integration_outbox`, destinos de webhook, despachante com retentativa e assinatura `X-Signature` | Saber na hora que uma entrevista foi lançada, mudou ou foi apagada | | |
| 4 | Feed `GET /events?after=` (30 dias de histórico) | Recuperar eventos perdidos e fazer a conferência diária | | |
| 5 | Expor o **modelo fiscal** (`fiscalModel`: `"NF"` ou `"RPA"`) e o **status da NF** (`invoiceStatus`: `"pending"` ou `"received"`) de cada entrevistador, sem o arquivo da NF. Pode ser em `GET /payables` ou numa rota própria, como o Connect preferir | Mostrar "NF recebida/pendente" e calcular o líquido do RPA | | |
| 6 | `FINANCE_EXTERNAL_ENABLED`: com a chave ligada, a baixa por comprovante dentro do Connect vira só leitura | Evitar que o mesmo Pix seja baixado nos dois sistemas | | |
| 7 | Testes de cada rota e exemplos JSON em `contract/v1/` | O Financeiro valida seus testes contra os mesmos exemplos | | |
| 8 | Cancelamento de baixa (`POST /payments/{ref}/reversal`) | Decidido pelo PO em 05/11 (Q4) e entregue pelo Connect; a tela do Financeiro é a fase 4 do plano | | |

- As entregas **1 e 2 são o caminho crítico**: sem elas o Financeiro só mostra contas, não paga.
- As entregas **3 e 4** entram juntas: sem feed e eventos a baixa fica sem conferência.
- A entrega **5** pode vir depois do primeiro pagamento, mas trava o "NF recebida/pendente" e o líquido do RPA vindos do Connect.

## Regras

1. Mudança **aditiva** (campo ou evento novo) entra no `v1`; mudança incompatível vira `/integrations/v2`, com o `v1` no ar até o Financeiro migrar.
2. Dinheiro é **string decimal** (`"40.00"`); datas `YYYY-MM-DD` no fuso de São Paulo; nomes em camelCase; paginação por cursor.
3. O **arquivo da NF fica no Connect**; só o modelo fiscal e o status chegam ao Financeiro (D8).
4. Evento é **só um aviso**, sem dado pessoal: o Financeiro relê o recurso na API.
5. Toda escrita leva `Idempotency-Key`. A baixa é **tudo ou nada**, com valor exato: se não fecha, é divergência para revisão humana. Nada é pago sem "Confirmar baixa".
6. **Paga não se apaga**: a regra vale também para a baixa externa.
7. A chave Pix completa só sai pela planilha de pagamento, com cada acesso auditado nos dois sistemas, e **nunca é gravada no Financeiro**.
8. **Cancelamento de baixa:** decidido pelo PO em 05/11 (Q4, dois motivos: `bank_reversal` e `wrong_match`) e no ar no Connect. Nenhuma tela do Financeiro o chama até a fase 4.
9. Nos testes do Financeiro, o Connect é sempre simulado, a partir dos exemplos de `contract/v1/`.
10. Em produção, só HTTPS, menos na rede Docker interna do Connect (`http://connect-prod-api:8000`); `/docs` e `/openapi.json` fora do ar nos dois sistemas.

## Casos negados

O que a API do Connect responde nas entregas pedidas (formato `{"detail", "code", "requestId"}`; o `detail` em pt-BR simples pode chegar à tela do Financeiro):

| Situação | HTTP | `code` |
|---|---|---|
| Token ausente, expirado ou de cliente desativado | 401 | `invalid_token` |
| Escopo da conta não cobre a rota | 403 | `insufficient_scope` |
| Baixa de entrevista que já está paga | 409 | `already_paid` (com a lista `interviewIds`) |
| Soma das entrevistas diferente do valor do Pix | 422 | `amount_mismatch` |
| Entrevista de outro entrevistador ou de outro projeto | 422 | `mixed_interviewer` |
| Entrevista sem valor ou não concluída | 422 | `not_payable` |
| Mesmo ID de transação Pix (`e2eId`) em outra baixa | 409 | `duplicate_e2e` |
| Mesmo `Idempotency-Key` com corpo diferente | 409 | `idempotency_conflict` |
| Limite de chaves completas por dia (5.000) ou de pedidos por minuto | 429 | `rate_limited` (com `Retry-After`) |
| Integração desligada no ambiente | 503 | `unavailable` |

## Critérios de aceite

- [ ] Cada uma das entregas 1 a 8 tem **data e responsável** registrados neste spec, ou a decisão de que não entra.
- [ ] `POST /payments` repetido com o mesmo `Idempotency-Key` devolve o mesmo resultado e não paga de novo; duas baixas simultâneas das mesmas entrevistas aplicam só uma.
- [ ] `payment-data` grava o acesso por pessoa no Connect e no Financeiro, e a chave completa não aparece em nenhum banco nem log do Financeiro.
- [ ] Derrubar o webhook e recuperar pelo feed funciona em até 5 minutos.
- [ ] Os exemplos JSON de `contract/v1/` passam nos testes do Connect e do Financeiro.
- [ ] Com `FINANCE_EXTERNAL_ENABLED` ligada, a baixa por comprovante dentro do Connect só lê.
- [ ] Um teste de fumaça com os dois `docker compose` vai do lançamento no Connect ao "Pago em" no Financeiro.

## Onde está no código

- Lado do Connect, a **construir**: lista de tarefas em [handoff/07 §7](../handoff/07-integracao-com-o-connect.md) (itens 6 a 12).
- Lado do Financeiro, a construir quando cada entrega chegar: [integracao-com-o-connect](integracao-com-o-connect.md).
- Origem do requisito: [handoff/07], [Reunião 21/10], decisões de 21/10 e 23/10 ([transcrição](../transcricoes/2026-10-23-respostas-do-financeiro-e-decisoes-do-po.md)), [Kickoff 03/11]. Tarefa no Jira: PF-6.

## Ajustes

- 2026-12-01 (**pedido novo ao time do Connect**): criar um projeto no Connect **não gera evento** para o Financeiro. O `create_project` não grava no outbox da integração, e o `project.created` vai só para o P+ Survey. Pedido, aditivo no `v1`: gravar `project.changed` (ou um tipo novo, `project.created`) na criação. Até lá, o Financeiro busca `GET /projects?updatedSince=` a cada `CONNECT_PROJECTS_SYNC_SECONDS` ([registro](../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md)).
- 2026-12-01: o time do Connect publicou em 30/11 o lado dele **completo** (entregas 1 a 8, mais adiantamento com baixa, devolução de lançamento e os campos novos do projeto) e um plano com o que falta no Financeiro. A fonte do contrato passa a ser o `contrato-api.md` e o `contract/v1/` deles, copiados aqui; a Q4 está decidida e a regra 8 muda ([registro](../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md)).
- 2026-11-05: o pedido cobre só o que falta, depois de conferir o código do Connect. O handoff/07 §7 está desatualizado: diz que os itens do orçamento "entram quando existirem", mas a API já os entrega. Precisa ser corrigido.
- 2026-11-12: o João mandou o guia do **Connect de dev** ([connect-dev-integracao-financeiro](../connect-dev-integracao-financeiro.md)). Pelo guia, **no dev** já existem as rotas das entregas 1 (`payment-data`, `pix-key-matches`), 2 (`POST` e `GET /payments`, `Idempotency-Key` de 24 h, erros `already_paid`, `amount_mismatch`, `mixed_interviewer`, `not_payable`, `duplicate_e2e`, `idempotency_conflict`), 4 (`GET /events`, só eventos com 5 s ou mais), 3 (webhook com `X-Signature`, HMAC-SHA256 de `"<X-Timestamp>.<corpo>"`, 10 tentativas) e 8 (`reversal`, erro `not_reversible`), além de `/projects/{id}/budget` e `/projects/{id}/fiscal-status` (parte da entrega 5: NF ou RPA e a situação da nota, sem nome nem arquivo). O guia **não** fala da entrega 6 (`FINANCE_EXTERNAL_ENABLED`) nem de datas de produção: continuam em aberto com o João. Data e responsável de cada entrega seguem em branco até o Connect preencher.
- 2026-11-12: em **produção** essas rotas só existem na rede interna do Connect (por fora respondem 404). Isso explica o 404 que o Financeiro viu no endereço público e muda a pergunta ao João: qual é o caminho de rede de produção até a API.
- 2026-11-12: o Financeiro já tem o cliente HTTP dessas rotas e um roteiro que confere o dev ([testar-com-o-connect-dev](../operations/testar-com-o-connect-dev.md)). O `reversal` só é usado nesse roteiro, para desfazer a baixa de teste: **nenhuma tela do Financeiro cancela baixa no Connect** até a decisão do PO sobre a Q4 (regra 8 acima).
- 2026-11-05: o limite de 5.000 chaves completas por dia vem do handoff/07 §3; o time do Connect pode propor outro valor, e o Financeiro pede só as chaves das planilhas do dia.
