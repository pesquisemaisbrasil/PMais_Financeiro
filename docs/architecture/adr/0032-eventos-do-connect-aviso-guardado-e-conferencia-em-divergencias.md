# 0032 — Eventos do Connect: o aviso é guardado e relido pela folha, e a conferência diária vai para Divergências

- **Status:** aceito
- **Data:** 2026-12-03
- **Quem decidiu:** técnico, na implementação da fase 2 da integração (pedido do Bruno de 03/12)

## Contexto

O Connect avisa por webhook e guarda os mesmos avisos num feed (`GET /events?after=`) por 30 dias. Cada aviso só diz o que mudou: quem recebe tem de reler o recurso pela API. Antes da fase 2, o Financeiro já relia o Connect por conta própria: os projetos que mudaram e a folha de cada projeto ligado a cada 30 s, além de uma leitura completa por dia. O `/advances` vem inteiro, sem `updatedSince`, e por isso era relido em todo projeto a cada rodada. Faltavam três coisas: reagir ao aviso, não perder o que o webhook não entregou e conferir o espelho com o Connect.

## Decisão

1. **O aviso é guardado, não processado na requisição.** O webhook confere a assinatura e a janela e guarda o aviso uma vez por `eventId` em `inbound_events`. Só ficam o tipo, o `seq` e o projeto ou a baixa a reler; o resto do `data` é descartado. A resposta é 204.
2. **Uma rodada dentro da API relê o Connect com as funções que já existem.** A cada 5 s ela junta os avisos guardados por projeto e chama `sync_payroll(only=…)` (a folha só daquele projeto), `sync_projects(incremental=True)` e `payments.dispatch`. Não existe uma segunda forma de gravar o espelho: a regra do mais novo (`connectUpdatedAt`) e a do "já pago aqui" continuam valendo.
3. **O feed tem cursor próprio** (`connect_feed_cursor`) e é lido a cada `CONNECT_FEED_SECONDS` e na subida, com a mesma deduplicação. O aviso que chegou pelo webhook não prova que o feed leu os anteriores. Se o Connect já apagou avisos não lidos, a rodada adianta a leitura completa do dia.
4. **Com o feed ligado, o `/advances` sai da rodada periódica.** O adiantamento passa a chegar pelo `advances.changed` (ou pelo feed em até 5 min) e pela leitura completa do dia.
5. **A conferência diária roda logo depois da leitura completa da folha.** Ela compara contagem e soma por situação do espelho com `/payables` e `/advances`, nos projetos ligados com movimento nos últimos 30 dias. A diferença vira uma linha em `connect_reconciliation_diffs`, mostrada na tela **Divergências** junto das baixas recusadas, com o mesmo **Marcar como resolvida**. Nada é corrigido sozinho.

## Alternativas consideradas

- **Processar o aviso na própria requisição:** o Connect espera resposta em até 3 s. Uma releitura lenta viraria timeout e reenvio. Contraria o guia.
- **Fila externa (Redis, RQ):** é mais uma peça para subir e operar no servidor local. O laço dentro da API já é o padrão das baixas e da busca dos projetos (`core/dispatcher.py`). Com mais de uma instância, a mesma releitura feita duas vezes não estraga nada: o espelho e as contas têm trava e chave única.
- **Montar o espelho pelo `data` do aviso:** o guia proíbe, e o aviso chega fora de ordem.
- **Usar o maior `seq` guardado como cursor do feed:** perderia o aviso que o webhook não entregou, quando um mais novo chegou por ele.
- **Tabela nova de divergências com tela própria:** a equipe já resolve as baixas recusadas em Divergências. A conferência entra na mesma lista, com `kind = conferencia` e a referência `conferencia-<id>`.

## Consequências

- Um lançamento chega à conta Do Connect em segundos pelo webhook, ou em até 5 min pelo feed. A busca de 30 s continua como rede de segurança dos itens.
- Ligar o feed muda a folha: sem webhook e sem feed, um adiantamento novo só aparece na leitura completa do dia. Por isso o feed é a chave (`CONNECT_FEED_SECONDS > 0`), e não o segredo do webhook.
- `interviewer.pix_changed` e `interviewer.fiscal_changed` ficam guardados como ignorados até a fase 3. A baixa desfeita (`payment.reversed`) continua paga no espelho e aparece na conferência até a fase 4.
- O projeto do Connect sem ligação com Cadastros não é conferido: o espelho dele só tem quem passou nos comprovantes (Q81).
- Código: `backend/api/connect_events.py`, `backend/services/connect_events.py`, `backend/services/connect_reconcile.py`, `backend/core/dispatcher.py`, `backend/services/connect_payroll.py` (`only`, `advances`). Migration `e8b0c2d4f6a8`.

## Atualização de 04/12/2026 (fase 3)

- `interviewer.fiscal_changed` com projeto relê a situação da nota da folha do projeto; sem projeto, chega como ignorado (a leitura completa do dia relê a nota de todos).
- `interviewer.pix_changed` passa a guardar o **id da pessoa** no Connect (`inbound_events.connect_interviewer_id`), a única exceção ao "só o projeto ou a baixa": é o que acha as contas Do Connect da pessoa com planilha já baixada, que ficam marcadas até a planilha sair de novo. Sem nome nem chave, e apagado com o aviso.
