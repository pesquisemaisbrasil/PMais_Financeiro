# ADR 0031: Integração com o Connect: contrato copiado e testado, rede interna e escrita travada até a virada

**Status:** Aceito (as decisões de produto Q4, Q63 e Q66 seguem os docs do Connect; o João confirma no PR)
**Data:** 01/12/2026

## Contexto

Em 30/11 o time do Connect publicou o lado dele completo: contrato `v1` com todas as rotas, webhook assinado, feed de eventos, adiantamento com baixa, cancelamento de baixa, devolução de lançamento e os campos novos do projeto (empresa, cliente, datas). Publicou também um plano com o que falta do nosso lado, em fases 0 a 6 ([registro de 01/12](../../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md)).

Até aqui o nosso contrato era uma cadeia de documentos (spec → `handoff/07` → guia do dev), escritos antes do adiantamento, da situação fiscal e do cancelamento. As respostas eram lidas campo a campo, sem nenhum teste contra os exemplos do Connect. Em produção, a integração do Connect só existe na rede Docker interna do servidor (`http://connect-prod-api:8000`); pelo endereço público ela responde 404. O cliente, por sua vez, exigia `https` em produção.

O Bruno quer testar já a conexão com o Connect de produção. Antes da virada, porém, uma baixa feita por aqui marcaria entrevistas reais como pagas e avisaria o entrevistador, e um pedido de chave completa entraria na trilha de acesso do titular.

## Decisão

- **Fonte única do contrato:** o `contrato-api.md` do Connect e os exemplos de `contract/v1/`, **copiados** para `backend/tests/contract/v1/`, com a origem (commit) em `ORIGEM.md` e o script `scripts/atualizar-contrato-connect.sh` para baixar de novo.
  - É cópia, não submódulo: o repositório do Connect é privado e o CI não teria acesso.
  - `handoff/07` e o guia do dev ficam como histórico.
- **Modelos do contrato** em `backend/schemas/connect_contract.py` (Pydantic, nomes do JSON, dinheiro em `Decimal`).
  - Toda resposta é lida por eles e ignora campo novo, porque a mudança do `v1` é aditiva.
  - Todo pedido é montado por eles e recusa campo a mais.
  - Resposta fora do contrato vira "fora do ar" (leitura) ou "não sei se aplicou" (escrita), sem levar o valor recebido para o log.
- **Teste do contrato** (`tests/test_contract_v1.py`). Ele falha quando:
  - um arquivo não tem modelo;
  - um exemplo traz campo que não lemos;
  - aparece um código de erro ou um tipo de evento sem decisão;
  - o pedido que montamos difere do exemplo.
- **Cliente HTTP:**
  - token renovado 60 s antes de vencer, com trava, porque o laço em segundo plano e as requisições dividem o mesmo token;
  - `X-Request-Id` em toda chamada da API.
- **Rede interna:**
  - em produção, `http://` só para `connect-prod-api` e `connect-dev-api`; todo o resto continua `https`;
  - a API entra na rede do Connect (`CONNECT_NETWORK`, alias `CONNECT_ALIAS`) por `deploy/compose.connect.yml`;
  - o `deploy/compose.sh` só inclui esse arquivo se a rede existir, e sem ela avisa e sobe sem a rede, para a atualização das 22h nunca falhar por isso.
- **Escrita travada até a virada** (`CONNECT_WRITES_ENABLED`, padrão `false`):
  - baixa, cancelamento e chave completa nem saem do Financeiro;
  - "Confirmar baixa" de PDF do Connect responde 409 antes de gravar qualquer coisa, para nada ficar pago só do nosso lado.
- **Conferência só de leitura** (`make conferir-connect`):
  - token só com escopos de leitura;
  - lê projetos, itens a pagar, adiantamentos, saldo, orçamento, situação fiscal e o feed, conferindo cada resposta pelo contrato;
  - não grava nada e não mostra dado pessoal.
- **Botão "Atualizar do Connect":** até o contrato trazer a empresa do projeto para o nosso cadastro (fase 6), a sincronização dos projetos **só preenche o espelho dos comprovantes** e não toca em nenhum projeto financeiro, nem no título: o número do Connect pode coincidir com o código de um projeto importado do sistema antigo, até de outra empresa. O botão sai de Cadastros (lá ele não mudaria nada); o **Trazer do Connect** da janela de comprovantes continua.
- **Conta de serviço só com os escopos de leitura até a virada** (`projects:read,payables:read,interviewers:read,events:read`). O `HttpConnect` nasce com a escrita travada (`writes_enabled=False`): só a API a liga, pelo `CONNECT_WRITES_ENABLED`. Com a trava, o laço de envio das baixas não mexe nos pedidos, e **Confirmar baixa** recusa antes de pedir o código do autenticador.
- **Ordem das fases:** a do Connect (0 a 6). O lançamento do Connect virar conta a pagar e a planilha com a chave completa ficam como condições da virada.

## Consequências

- **Contrato novo:** mudou no Connect, é preciso rodar o script, rever o diff e ajustar os modelos. O teste aponta o que falta decidir.
- **Virada:** ligar a escrita é uma linha no `deploy/.env`, mais o `FINANCE_EXTERNAL_ENABLED` do lado do Connect (João).
- **Botão sem criar projetos:** ele deixa de criar o projeto financeiro que antes chegava sozinho (Ajuste de 11/11 do spec da integração). Volta a criar na fase 6, já com a empresa.
- **Alternativas descartadas:**
  - Submódulo do repositório do Connect: o CI não alcança o privado.
  - Ler o Connect de produção pelo endereço público: as rotas não existem lá.
  - Testar escrita em produção antes da virada: mexeria em pagamento real.

## Atualização de 01/12/2026 (tarde): fase 6, parte 1, antecipada

A pedido do Bruno ([registro](../../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md)), o projeto do Connect entra em Cadastros antes das fases 1 a 5:

- **Empresa no P+ Connect** (`companies.connectCompany`: `pesquisemais` ou `ihea`, no máximo uma empresa daqui para cada) é escolhida em Cadastros → Empresas.
- O projeto do Connect com `company` ligado entra em Cadastros nessa empresa, com o código igual ao ID do Connect e marcado com `projects.connect_project_id`. Só os marcados são atualizados depois, e só o título acompanha o Connect (desde 02/12, a situação também).
- Um projeto daqui com o mesmo número na mesma empresa e sem marca (importado do sistema antigo ou cadastrado à mão) **nunca é tocado**: conta como "coincide", para ligar à mão no futuro.
- Projeto sem `company` ou de empresa não ligada fica só no espelho dos comprovantes, e o aviso diz por quê.
- **Busca periódica** (`CONNECT_PROJECTS_SYNC_SECONDS`, desligada por padrão): `GET /projects?updatedSince=<maior updatedAt visto − 5 min>`. Isso é necessário porque a criação de projeto no Connect não gera evento.
- O botão **Atualizar do Connect** volta a Cadastros e mostra o resumo.

Substitui, para os projetos com empresa ligada, a decisão da manhã de não criar nem renomear projeto até a fase 6. O resto da fase 6 continua depois: cliente, datas e devolução.

## Atualização de 02/12/2026: o projeto do Connect não se altera aqui e se completa aqui

A pedido do Bruno ([registro](../../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md)):

- **O que vem do Connect** fica guardado no espelho (`project_refs`, migration `b9d1f3a5c7e0`): código, ROC, situação, empresa, cliente (código e nome), início, fim previsto, prazo, valor por entrevista e orçamento. Na tela, aparece só para ler.
- **No projeto de Cadastros:**
  - o número e o nome acompanham o Connect e **não se editam**: o que vier na edição é ignorado, para uma janela aberta enquanto o Connect renomeia o projeto não travar o salvar;
  - a situação também acompanha o Connect: `finished` vira encerrado, `active` vira em andamento;
  - a unidade tem de ser da empresa com que o projeto veio (422);
  - o projeto do Connect **não se exclui** (409).
- **O financeiro completa** o cliente, a unidade, o centro de custo, as observações e o inativo. A lista mostra a origem (**Do Connect** ou **Do Financeiro**), **Completar cadastro** e um filtro por origem.
- **O cliente do Connect não liga sozinho** a um cliente daqui. Ele aparece como "Cliente no Connect", e o financeiro escolhe o cliente do cadastro (criar ou ligar sozinho continua na Q52).
- **A empresa fica a da criação:** trocar a empresa de um projeto que já tem lançamento aqui é decisão do financeiro.
- **Nada é escrito no Connect.**

## Atualização de 03/12/2026: a folha do Connect vira conta a pagar antes da virada

A pedido do Bruno ([registro](../../transcricoes/2026-12-03-folha-do-connect-e-detalhes-da-baixa.md)), o lançamento do Connect virar conta a pagar sai das condições da virada e entra agora, só com leitura (`services/connect_payroll.py`):

- **Chave própria, desligada por padrão** (`CONNECT_PAYROLL_ENABLED`): no servidor, a folha liga só na virada ou quando a equipe parar de lançar a folha no sistema antigo. Antes disso a conta do Connect não se paga por aqui, e a mesma folha apareceria duas vezes (a do Connect e a do relatório do sistema antigo). Com ela ligada, **`CONNECT_PAYROLL_FROM`** é obrigatória: só entra o que o Connect lançou a partir desse dia, porque, com a escrita travada, o Connect não fica sabendo do que o sistema antigo pagou.
- **Na mesma rodada** da busca dos projetos (`CONNECT_PROJECTS_SYNC_SECONDS`): para cada projeto do Connect ligado a um projeto de Cadastros, `GET /payables` do projeto inteiro (só o que mudou, e tudo uma vez por dia), e o espelho `connect_payable_items` é atualizado.
- **Um lançamento agrupado por projeto × data de pagamento**, com uma linha por pessoa, marcado com a chave `connect:<projeto do Connect>:<vencimento>` em `payables.importKey`. Essa coluna já tinha índice único (a chave das linhas do relatório do sistema antigo), então duas rodadas ao mesmo tempo não duplicam a conta, sem migration nova.
- **Plano de contas 006.047 e forma PIX** fixos no código (decisão do Bruno; a forma espera a Q73). Projeto sem unidade ou centro de custo em Cadastros espera.
- **Conta com baixa ou de mês fechado não é recalculada.** Isso não acontece antes da virada, porque a baixa pelo PDF do Connect continua travada.
- **Nome da pessoa copiado do Connect** para `payable_items.name` (o nome de exibição), com o tipo do documento e a situação da NF. Inventário de dados e ROPA atualizados.
- A planilha com a chave completa continua condição da virada.

## Atualização de 04/12/2026: o projeto do Connect chega sem empresa

O Connect tirou a empresa que fatura do projeto (`company`, PR #197 de lá, pergunta 136 revisada em 01/12): a empresa é escolhida no Financeiro. Decisão do Bruno ([registro](../../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md)):

- **Todo projeto do Connect entra em Cadastros sem empresa**, com a etiqueta "Completar cadastro". A empresa sai da **unidade** escolhida ao completar o cadastro, como em qualquer projeto, e muda se a unidade mudar.
- Sem empresa, o projeto segura o número em todas as empresas: um projeto daqui com o mesmo número, de qualquer empresa e sem marca, continua **nunca tocado** e conta como "coincide".
- Saem `companies.connectCompany` (a **Empresa no P+ Connect** de Cadastros → Empresas), `project_refs.company`, os avisos "sem empresa no Connect" e "empresa não ligada" e a recusa de unidade de outra empresa (migration `c3e5a7b9d1f4`).
- A cópia do contrato perdeu o `company` em `projects` e `project.changed`, como no commit `fa6a2943` do Connect.

Substitui a ligação por empresa da atualização de 01/12 (tarde) e, da atualização de 02/12, as regras "a unidade tem de ser da empresa com que o projeto veio" e "a empresa fica a da criação".

**Revisão da entrega (04/12):**

- O projeto do Connect sem empresa aparece para todas as contas (ADR 0029), mas **só quem vê todas as empresas o completa** (409 para as outras, e o Editar some na tela): a unidade escolhida o levaria para a empresa de quem completou. Quem deve completar e se a conta restrita deve vê-lo ficou para a Vivi (Q82).
- **A folha e a conferência diária só leem o projeto pronto** (unidade, centro de custo, não encerrado). Com os cerca de 1.400 projetos do Connect em Cadastros, ler todos a cada rodada passaria do limite de chamadas do Connect. O projeto lido pela primeira vez traz também os adiantamentos.
