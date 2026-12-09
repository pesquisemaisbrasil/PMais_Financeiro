# Virada do P+ Connect

A virada é o dia em que **a baixa dos entrevistadores passa a sair do Financeiro**: o comprovante Pix é lido aqui, a equipe confere, clica em **Confirmar baixa**, e o Financeiro manda a baixa para o Connect. Até lá, o Financeiro só lê o Connect, e a escrita fica travada ([ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)).

Este guia é o roteiro do dia: o que conferir antes, a ordem de ligar, como acompanhar e como voltar atrás. A configuração de leitura (conta de serviço, rede interna, `make conferir-connect`, projetos, folha e eventos) está no [DEPLOY.md, seção 11](../../DEPLOY.md#11-p-connect-pela-rede-interna).

## Quem faz o quê

| Quem | O quê |
|---|---|
| **João** (PO e Connect) | Autoriza o dia. No Connect: dá os escopos de escrita à conta `financeiro-prod`, fecha os envios abertos e liga o `FINANCE_EXTERNAL_ENABLED` |
| **Vivi** (operação financeira) | Escolhe o dia de corte (o primeiro dia sem a folha no sistema antigo), faz a primeira baixa real e avisa a equipe |
| **Bruno** (servidor do Financeiro) | Muda o `deploy/.env`, sobe e acompanha (`make chamadas-connect`, Divergências) |

## Antes do dia

Pode ser feito dias antes. Nada aqui paga nem muda o Connect.

1. **Versão no servidor** com a Conferência do Connect (desde 08/12; sem ela, ligar a folha cria as contas Do Connect sem aprovação): `make status` mostra o commit da `development` e `make logs SERVICO=api` não tem erro de subida. Se faltar, `make atualizar`.
2. **Leitura verde:** `make conferir-connect` termina com "Tudo certo".
3. **Projetos:** `CONNECT_PROJECTS_SYNC_SECONDS=60` ligado, e os projetos que vão ser pagos estão completos em **Cadastros → Projetos** (unidade e centro de custo). Projeto sem cadastro completo não entra na folha.
4. **Eventos:** webhook cadastrado no Connect (`webhook-set`), `CONNECT_WEBHOOK_SECRET` e `CONNECT_FEED_SECONDS=300` no `deploy/.env`. Para conferir, `make chamadas-connect` mostra a linha `entrada  POST  /integrations/v1/connect-events  204`. Se aparecer `401`, ou o segredo daqui não bate com o do Connect, ou o relógio de um dos servidores está mais de 5 minutos fora (o aviso traz a hora em que saiu). Confira o relógio (`date` nos dois) antes de trocar o segredo.
5. **Perguntas abertas que mudam o dia** ([perguntas-abertas.md](../planning/perguntas-abertas.md)). Cada uma precisa estar respondida, ou aceita como está:
   - **Q70:** o que fazer com a baixa recusada pelo Connect (hoje, resolver só registra e as entrevistas continuam reservadas);
   - **Q75:** comprovante que paga entrevista sem conta "Do Connect";
   - **Q79:** adiantamento na transição para a folha do Connect;
   - **Q71:** quem pode desfazer baixa;
   - **Q83:** segunda planilha da mesma conta.
   - **Q90:** baixa pelos comprovantes de um item que ainda espera a Conferência do Connect (desde 08/12).
6. **Dia de corte** combinado com a Vivi: vai no `CONNECT_PAYROLL_FROM`. Só entra na folha daqui o que o Connect lançou a partir desse dia.
7. **Backup:** `make backup` no dia, antes de mudar qualquer coisa.

## No dia, nesta ordem

A ordem importa: o Financeiro liga primeiro, faz uma baixa real e, só depois de ela dar certo, o Connect fecha a baixa por comprovante dele.

Enquanto os dois estão ligados, o mesmo Pix não paga duas vezes:
- se o Connect já baixou aquelas entrevistas, a baixa daqui volta recusada (`already_paid`);
- se o ID da transação já foi usado lá, volta recusada (`duplicate_e2e`);
- as duas recusas aparecem em **Divergências**;
- no sentido contrário (baixa feita aqui, e o PDF enviado depois no Connect), o Connect mostra o comprovante como **duplicado** na tela dele, e nada chega aqui.

1. **João, no Connect: escopos de escrita.** O `scopes` **troca a lista inteira**: o comando leva os quatro de leitura e os três de escrita. Se faltar um de leitura, projetos, folha e eventos param; se faltar um de escrita, a primeira baixa é recusada.

   ```
   python scripts/create_service_client.py scopes --client-id financeiro-prod \
       --scopes projects:read,payables:read,interviewers:read,events:read,payments:write,interviewers:pix:read,pix:match
   python scripts/create_service_client.py list
   ```

   Pronto quando o `list` mostra os sete na linha `financeiro-prod`. O `payables:return` (devolver lançamento) não entra: não há devolução ao Connect (Q66, decisão de 04/12).
2. **Bruno, no `deploy/.env`:**

   ```
   CONNECT_WRITES_ENABLED=true
   PAYMENT_DISPATCH_SECONDS=60
   CONNECT_PAYROLL_ENABLED=true
   CONNECT_PAYROLL_FROM=AAAA-MM-DD
   ```

   Depois, `make subir`. O que cada uma faz:
   - `CONNECT_WRITES_ENABLED`: destrava a baixa, o desfazer baixa e a planilha com a chave Pix completa;
   - `PAYMENT_DISPATCH_SECONDS`: reenvia sozinho o que ficou esperando o Connect;
   - `CONNECT_PAYROLL_ENABLED` e `CONNECT_PAYROLL_FROM`: a folha do Connect, a partir do dia de corte, chega à **Conferência do Connect** e, aprovada lá, vira conta a pagar "Do Connect" (desde 08/12).
3. **Conferir:**
   - `make conferir-connect` continua verde;
   - `make logs SERVICO=api` sem erro;
   - em **Conferência do Connect**, os lançamentos do dia de corte em diante aparecem nos minutos seguintes; aprovado um deles, a conta Do Connect aparece em **Contas a pagar**.
4. **Primeira baixa real, pequena (Vivi).** Planilha de pagamento de uma conta Do Connect, pagamento no banco, PDF do comprovante em **Comprovantes**, conferir e **Confirmar baixa**. Pronto quando:
   - a baixa aparece como "Baixa aplicada no Connect";
   - no Connect, as entrevistas dessa pessoa aparecem pagas;
   - `make chamadas-connect HORAS=1` mostra `POST /integrations/v1/payments` com `201`.
5. **João, no Connect: fechar os envios abertos.** Com o `FINANCE_EXTERNAL_ENABLED` ligado, o Connect não deixa mais confirmar nem cancelar um envio de comprovantes. Antes de ligar, **nenhum envio aberto**: cada um é confirmado (se os Pix dele já foram pagos no banco) ou cancelado. Senão, esses Pix ficam como "a pagar" nos dois sistemas e entram de novo na próxima planilha.
6. **João, no Connect:** liga `FINANCE_EXTERNAL_ENABLED=true`. A baixa por comprovante dentro do Connect fica só de consulta, e a baixa passa a vir só daqui.
7. **Vivi avisa a equipe:** a partir de agora, **planilha, comprovante e baixa só no Financeiro**. A planilha do Connect continua aberta lá, mas uma planilha em cada sistema para as mesmas pessoas é o caminho para pagar duas vezes (Q83).

## Como acompanhar

**`make chamadas-connect`** (ou `HORAS=1`, até 90 dias) resume as chamadas entre o Financeiro e o Connect: cada rota, a resposta, quantas vezes, o tempo médio e a mais lenta. No fim, as **10 últimas falhas**, com a hora e o Id. Ele lê a tabela `integration_call_logs`, que guarda só a direção, a rota sem ids, a resposta, a duração e o Id. Corpo, parâmetros e dado pessoal nunca entram. As leituras que deram certo ficam 7 dias, e o resto, 90 dias: numa janela maior que 7 dias, a conta das leituras sai incompleta.

| O que aparece | O que quer dizer | O que fazer |
|---|---|---|
| `401` em `/oauth/token` | O segredo da conta de serviço não bate | Conferir `CONNECT_CLIENT_SECRET` com o João |
| `403` nas rotas de escrita | A conta não tem o escopo de escrita | Passo 1 do dia. **A baixa recusada por 403 não sai de novo sozinha**: fica em Divergências, com as entrevistas reservadas (Q70) |
| `401` em `entrada` | O segredo do webhook não bate, ou o relógio de um dos servidores está mais de 5 minutos fora | Conferir o relógio e depois o `CONNECT_WEBHOOK_SECRET` com o João |
| `429` | O Connect pediu para ir mais devagar (ou o teto diário da chave completa) | Esperar; se repetir, falar com o João |
| `5xx`, `sem_conexao` | O Connect fora do ar. Com `sem_conexao`, o pedido nem saiu | A baixa fica esperando e é reenviada sozinha; nada é pago no escuro |
| `tempo_esgotado`, `erro_de_rede` | O Connect lento, ou a conexão caiu no meio. **Num POST, o pedido pode ter chegado** | Nada a fazer: antes de mandar de novo, o Financeiro pergunta ao Connect se a baixa já foi aplicada |

Para achar uma chamada no log do Connect, o João procura o **Id** da lista de últimas falhas. Na saída, ele é o `X-Request-Id` que o Financeiro manda; na entrada, o `eventId` do aviso. A recusa do Connect também aparece no log da API (`make logs SERVICO=api`), como "O Connect recusou (motivo, pedido Id)".

Aviso que o Connect manda com mais de 64 KiB (`413`) ou mais de 600 por minuto (`429`) é recusado antes da rota e não aparece no `make chamadas-connect`. No `429`, o Connect tenta de novo mais tarde; no `413`, ele marca a entrega como falha e avisa a equipe dele ("O aviso de eventos para o Financeiro falhou"). Nos dois casos, o feed recupera o aviso em até 5 minutos.

Na primeira semana, olhe todo dia:
- **Divergências:** baixa recusada pelo Connect e diferença da conferência diária;
- `make chamadas-connect`: a soma "Com erro" perto de zero.

## Voltar atrás

Se algo der errado depois da virada:

1. **Bruno: baixas no meio do caminho.** Antes de desligar, em **Contas a pagar**, na aba **Baixas** das contas Do Connect, anote as baixas "Aguardando o Connect" e "Desfazendo no Connect".
   - Com a escrita desligada, elas ficam paradas aqui, e no Connect essas entrevistas continuam "a pagar".
   - Se a equipe fizer uma planilha no Connect antes de baixá-las lá, a mesma pessoa recebe duas vezes.
   - Entregue a lista à Vivi: esses comprovantes são baixados no Connect **antes da próxima planilha**.
2. **João:** `FINANCE_EXTERNAL_ENABLED=false` no Connect. A equipe volta a dar baixa por comprovante lá.
3. **João:** volta a conta `financeiro-prod` só aos escopos de leitura, como antes da virada:

   ```
   python scripts/create_service_client.py scopes --client-id financeiro-prod \
       --scopes projects:read,payables:read,interviewers:read,events:read
   ```

4. **Bruno:** `CONNECT_WRITES_ENABLED=false` no `deploy/.env` e `make subir`.
   - A baixa que ainda não chegou ao Connect fica **esperando**, e nada é pago no escuro.
   - Quando a escrita voltar, ela sai sozinha. Se o mesmo Pix já tiver sido baixado no Connect nesse meio tempo (passo 1), o Connect recusa (`already_paid` ou `duplicate_e2e`) e a baixa vai para **Divergências**.
   - O desfazer baixa pendente segue a mesma regra.
5. **Se a folha voltar para o sistema antigo:** `CONNECT_PAYROLL_ENABLED=false`, senão a mesma folha aparece nos dois lugares. As contas Do Connect que já existem ficam como estão.

Nada disso apaga dado: as baixas já aplicadas continuam aplicadas nos dois lados.
