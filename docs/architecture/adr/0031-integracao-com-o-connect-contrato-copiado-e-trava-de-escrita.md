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
