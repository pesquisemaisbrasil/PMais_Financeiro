# Spec: Relatórios e análises

> **Módulo 7 — Relatórios e fluxo de caixa.** Ordem e estado em [planning/roadmap](../planning/roadmap.md).

Contrato das consultas, das análises gerenciais e da exportação. Primeiro: consultas a pagar/receber, resultado por projeto e relatório de folha. Depois: fluxo de caixa, DRE, fluxo mensal e recebimentos de projeto × ano.

## Comportamento

| Relatório | Ordem | O que mostra |
|---|---|---|
| Lançamentos a pagar | 1 | Filtros por programação, empresa, fornecedor, projeto e centro de custo, com intervalo de datas. Colunas: programação, pagamento, fornecedor, plano de contas, valor líquido, pago, pendente, projeto, unidade, centro de custo, empresa, conta, situação e descrição [SGE4B §5.6] |
| Lançamentos a receber | 1 | O mesmo, com cliente |
| Relatório do projeto | 1 | Por projeto, para fechar relatório: orçamento, lançado, pago, a pagar, saldo e **anexos de todos os lançamentos** de Contas a pagar (planilhas, comprovantes, notas), com link para cada lançamento. Abre pelo código do projeto na lista de Contas a pagar. Não é onde se paga [Kickoff 03/11 12:41–13:23] |
| Resultado por projeto | 1 | Por projeto: receita, custo por rubrica (planejado × realizado), margem, resultado, causa; filtros por área, gestora, cliente, mês de venda/execução, status e resultado |
| Causas de resultado negativo | 1 | Contagem e valor por causa, por período e por área (base para aprender o orçamento) |
| Folha e pagamentos de campo | 1 | Por ciclo, projeto e pessoa: quantidades, valores, exceções, pago e devolvido |
| Wallet consolidada | 1 | Todos os projetos em campo com semáforo, % consumido e projeção (painel da direção) |
| Fluxo de caixa | 1 | Diário/semanal/mensal: previsto (**provisões** do orçamento + títulos em aberto por vencimento) × realizado (baixas), saldo projetado por conta e consolidado. É o que a direção usa para saber quanto vai precisar em cada data. O do SGE4B "fica confuso" e é refeito à mão [Reunião 21/10 29:38–30:44, 47:49–48:25] |
| Extrato × despesas | 1 | Saída do extrato × baixas do sistema por dia e por mês, com a diferença explicada (voltas, pendências, não conciliado). Exportável: hoje essa tela não gera relatório [Reunião 21/10 17:01–20:36] |
| DRE | 2 | Por linha do DRE e período, competência; por empresa, unidade, projeto ou centro de custo |
| Fluxo mensal | 2 | Entradas e saídas por mês e por plano de contas, comparando meses |
| Recebimentos de projetos × ano | 2 | Recebido por projeto e por mês dentro do ano |
| Previsto × realizado | 2 | Por dimensão, orçado × realizado com desvio em R$ e % |

- Em todos: filtros combináveis, escolha de colunas, ordenação, agrupamento, totais e subtotais, **salvar filtro favorito** e indicadores clicáveis.
- Exportação **XLSX, CSV e PDF**. Impressão com cabeçalho dos filtros usados, data/hora e usuário.

## Regras

1. Totais do relatório = soma exata das linhas exibidas (mesma interseção de filtros).
2. DRE e "Resultado por projeto" usam **competência**. O fluxo de caixa e o relatório de contas pagas usam a **data de baixa** (realizado), nunca a data do lançamento; o previsto usa o vencimento. No SGE4B o relatório puxa pela data de lançamento e não bate com o extrato quando há volta [Reunião 21/10 17:01–17:40].
3. Períodos fechados ficam congelados. Um lançamento novo em período fechado é impossível ([bancos-e-conciliacao](bancos-e-conciliacao.md) regra 6).
4. O usuário só vê as linhas do seu escopo. Os totais não incluem o que está fora dele.
5. Exportação com nome de pessoa de campo grava `export_log`. Nenhum relatório exporta chave Pix completa ou CPF (só o lote faz isso).
6. Exportação: campos de texto saem como texto (evita injeção de fórmula), como no Connect.
7. Relatório pesado (> 50 mil linhas, a validar) roda em segundo plano e avisa quando estiver pronto.

## Casos negados

| Situação | HTTP | `detail` |
|---|---|---|
| Supervisor abre relatório financeiro geral | 403 | Seu perfil não permite essa ação |
| Período inicial maior que o final | 422 | A data inicial deve ser anterior à final |
| Exportação acima do limite síncrono | 202 | Relatório grande — avisaremos quando o arquivo estiver pronto |

## Critérios de aceite

- [ ] O filtro por empresa + unidade + projeto + centro de custo + linha do DRE traz exatamente a interseção, e os totais batem com a soma das linhas.
- [x] Na exportação, aparecem os filtros usados, os totais e os IDs dos títulos (serve para auditoria e migração).
- [x] O relatório do projeto 1804 mostra orçamento, lançado, pago, a pagar, saldo e os anexos de todos os seus lançamentos; clicar no código do projeto em Contas a pagar abre esse relatório.
- [ ] O resultado por projeto de um projeto fechado bate com o fechamento financeiro dele.
- [x] O DRE do mês bate com a soma das contas analíticas vinculadas a cada linha.
- [x] O fluxo de caixa previsto da próxima semana lista os títulos em aberto por vencimento, e o realizado as baixas.
- [x] Um favorito salvo reabre com os mesmos filtros e colunas.

## Onde está no código

- Relatório do projeto: `backend/services/project_report.py`, `backend/api/project_reports.py` (`GET /reports/projects` e `GET /reports/projects/{código}`), `backend/schemas/project_report.py`, tela em `frontend/src/app/(app)/relatorios/projeto/page.tsx` (`/relatorios/projeto`, e `?codigo=` para um projeto). Testes: `backend/tests/test_project_report.py`, `frontend/e2e/relatorio-do-projeto.spec.ts`.
- Fluxo de caixa: `backend/services/cash_flow.py`, `backend/api/cash_flow.py`, tela `frontend/src/app/(app)/relatorios/fluxo-de-caixa/page.tsx`. Testes: `backend/tests/test_fluxo_de_caixa.py`, `frontend/e2e/fluxo-de-caixa.spec.ts`.
- DRE e fluxo mensal: `backend/services/dre.py` (`basis` competência ou caixa), `backend/api/dre.py` (`/reports/dre` e `/reports/monthly-flow`), a tela das duas em `frontend/src/components/DreScreen.tsx`. Testes: `backend/tests/test_dre.py`, `backend/tests/test_fluxo_mensal.py`, `frontend/e2e/dre.spec.ts`, `frontend/e2e/relatorios-fase-2.spec.ts`.
- Recebimentos de projetos × ano: `backend/services/project_receipts.py`, `backend/api/project_receipts.py` (`/reports/project-receipts`), tela `frontend/src/app/(app)/relatorios/recebimentos-projetos/page.tsx`. Testes: `backend/tests/test_recebimentos_projetos.py`, `frontend/e2e/relatorios-fase-2.spec.ts`.
- Favoritos: `frontend/src/lib/favorites.ts` (com `favorites.test.ts`) e `frontend/src/components/SavedFilters.tsx`.
- Resultado por projeto: `backend/services/project_result.py`, `backend/api/project_result.py` (`/reports/project-result`), tela `frontend/src/app/(app)/relatorios/resultado-por-projeto/page.tsx`. Testes: `backend/tests/test_resultado_por_projeto.py`, `frontend/e2e/relatorios-fase-2.spec.ts`.
- Os demais relatórios: a criar na implementação do módulo, na estrutura de [handoff/02](../handoff/02-arquitetura-e-stack.md).

Origem do requisito:

- [Reunião 21/10 17:01–20:36, 47:49–48:25]: data de baixa, extrato × despesas, fluxo de caixa.
- [Kickoff 03/11 12:41–13:23]: relatório do projeto.


- [SGE4B §5.6, §6.3, §10 CT-07, CT-10].
- [S1 09:37–11:20; S2 01:15]: positivo/negativo e causas; [SWOT §8.1] métricas.

## Ajustes

- 2026-12-04 (**orçamento do relatório espera a Q40**, revisão da fase 3): o `budget` que `GET /projects` manda (e o espelho guarda) é só o **teto das entrevistas**; o orçamento total (`budgetTotal`) e o que sobra vêm de `GET /projects/{id}/budget`. Subtrair do teto tudo o que foi lançado daria um saldo errado, então o relatório continua com "—" até a Q40 trazer o `/budget` (`test_the_budget_waits_for_the_connect_budget_route`).

- 2026-11-03: entra o **relatório do projeto** (orçamento, lançado, pago, a pagar, saldo e anexos de todos os lançamentos), que substitui a tela de pagamento por projeto ([kickoff com o financeiro](../transcricoes/2026-11-03-kickoff-com-o-financeiro.md), K4).
- 2026-11-11 (**relatório do projeto entregue, para o piloto**): **Relatórios → Relatório do projeto** abre a lista dos projetos (com lançado, pago e a pagar de cada um) e, por projeto, o relatório: cartões de **orçamento**, **lançado**, **pago**, **a pagar**, **saldo do orçamento**, **gasto total** e **provisionado a pagar**; o aviso "Aqui não se paga"; a lista **Lançamentos de Contas a pagar** com **só a parte do projeto** em cada conta (valor, pago e pendente; a conta repartida entre projetos mostra a parte de cada um, e a diferença de centavos fica com o último), com o total no pé; as **provisões em aberto** à parte; e os **documentos de todos os lançamentos**, que baixam do próprio relatório (cada download fica no histórico da conta). O **código do projeto** na lista de Contas a pagar abre o relatório, e **Pagar em Contas a pagar** volta para a lista já filtrada pelo projeto. Regras: usa o **valor líquido** da conta (Q39); **conta cancelada, substituída ou excluída não é gasto** e fica de fora, nos totais e nas linhas (os totais são a soma exata das linhas); **provisão não é gasto** e não entra no lançado; só **admin e financeiro** abrem. O **orçamento** e o **saldo** ficam em "—" até o Financeiro ler o orçamento do Connect (Q40). Fora desta entrega: impressão, exportação, margem, e o resultado por projeto.
- 2026-11-17 (**busca no relatório do projeto**, testes de 16/11, A20, [registro de 16/11](../transcricoes/2026-11-16-testes-em-conjunto-com-o-financeiro.md)): a lista de projetos do relatório ganha a busca pelo **número ou nome** ("aqui só tem 2, mas daqui a pouco vai ter 2000"), sem acento e sem maiúscula. Cada projeto mostra tudo o que já foi lançado nele, de qualquer data: não há filtro de período a ajustar.
- 2026-11-25 (**número da conta na exportação**, PF-73): a planilha de Contas a pagar (Excel e CSV) ganha a coluna **Nº da conta** e a de Contas a receber a coluna **Nº do título**, no fim da linha, para auditoria e migração. Elas ficam por último para as outras colunas não mudarem de posição (a impressão e os totais continuam iguais), e não entram no total. Com isso, as listas de Contas a pagar e a receber cumprem o relatório de lançamentos da fase 1, menos o filtro por linha do DRE e os favoritos, que vão com o DRE (PF-76).
- 2026-11-25 (**DRE e Resultado por projeto**, decisões do Bruno, [registro de 25/11](../transcricoes/2026-11-25-decisoes-dos-relatorios.md)): o **DRE usa os grupos do plano de contas** importados do SGE4B, e cada grupo vira uma linha do DRE. O vínculo pode ser mudado em Cadastros, e a Vivi confere (fecha a parte do DRE da F3). O **Resultado por projeto espera** o Connect real (o planejado vem do orçamento) e a lista de causas do resultado negativo.
- 2026-11-25 (**fluxo de caixa**, PF-74): a tela **Relatórios → Fluxo de caixa** (`GET /reports/cash-flow`, só lê) mostra, por **dia, semana (de segunda a domingo) ou mês**, as **entradas e saídas previstas** e **realizadas** e o **saldo projetado** acumulado. Ela abre desta semana até 4 semanas depois, e o período vai até 3 anos e 400 períodos. Cada parte:
  - **Previsto:** o que ainda falta pagar ou receber dos títulos em aberto, pelo vencimento, com as **provisões** do Contas a pagar. A conta parcial entra pelo que falta.
  - **Realizado:** as baixas e os recebimentos que valem (sem estornados nem Pix devolvidos), pela data do dinheiro.
  - **Saldo:** parte do **saldo inicial das contas bancárias ativas que entram no fluxo de caixa** ("Entra no fluxo de caixa", de 24/11). O que a conta movimentou antes da data do saldo já está nele. A conta que começa dentro do período entra na data do saldo dela. A conta fora do fluxo (cartão, Caixinha) não entra no saldo nem no realizado.
  - **Atraso:** o que está em aberto e venceu **antes do período** aparece à parte (a receber e a pagar) e **já entra no saldo projetado**, para não sumir da conta.
  - **Por conta bancária:** só o realizado, porque o previsto não tem conta até a baixa.
  - **Ver:** abre os títulos e as baixas do período (`GET /reports/cash-flow/detail`), com o link para cada um.
  - **Exportar Excel** (`/reports/cash-flow/export`): os períodos, com o saldo inicial e o atraso na primeira linha. O saldo, que é acumulado, fica fora do total.

  A tela é bloqueável por pessoa (`fluxo-de-caixa`). Ainda **fora**: a transferência entre empresas (F15) não é eliminada no consolidado; não há filtro por empresa; e o consumo do orçamento lido do Connect não entra, porque as provisões são as do Financeiro.
- 2026-11-25 (**extrato × despesas exportável**, PF-74): a aba **Extrato × sistema** da Conferência bancária, que já comparava as saídas do extrato com as baixas por dia (PF-71), ganha **Exportar Excel** (`/bank-accounts/{id}/difference/export`): uma linha por dia (saídas do extrato, baixas do sistema e diferença), o total, e na primeira linha a conta, o mês e o que explica a diferença (saídas sem par, baixas sem linha e voltas).
- 2026-11-25 (**DRE**, PF-76, decisão do Bruno de usar os grupos): a tela **Relatórios → DRE** (`GET /reports/dre`, só lê) mostra **Receitas**, **Despesas** e **Resultado** (receitas menos despesas) por mês, de 1º de janeiro até hoje ao abrir, com até 24 meses. As regras:
  - **Linhas:** cada **grupo do plano de contas** é uma linha, na ordem do código do grupo, com as **contas analíticas** dele embaixo (botão Mostrar as contas). A conta sem grupo vai para "Sem grupo". O grupo que tem conta de receita e de despesa aparece uma vez em cada bloco. A linha é sempre a soma das contas dela.
  - **Competência:** a do título. A conta a pagar sem competência usa o mês da emissão.
  - **Valor:** o **principal** do título, sem os acréscimos, descontos e impostos. As linhas de dedução ficam para quando a Vivi definir o DRE completo.
  - **Fora:** cancelado, substituído, excluído e as **provisões**, que são estimativa.
  - **Filtros:** empresa, unidade, projeto e centro de custo. Com o projeto, a conta repartida entre projetos entra só com a **parte do projeto**. Exportar com um filtro de cadastro que não existe mais dá 422 "O filtro de ... não existe mais. Limpe e escolha de novo".
  - **Exportar Excel** (`/reports/dre/export`): as linhas, as contas e o resultado, com o período e os filtros na primeira linha e sem linha de total, porque as linhas já são subtotais umas das outras.

  A tela é bloqueável por pessoa (`dre`). **Falta da PF-76:** o fluxo mensal por plano de contas, os recebimentos de projetos × ano, o previsto × realizado (depende do orçamento) e o filtro favorito salvo.
- 2026-11-26 (**fluxo mensal, recebimentos de projetos × ano e favoritos**, PF-76; decisões do Bruno sobre o favorito no [registro de 26/11](../transcricoes/2026-11-26-favoritos-dos-relatorios.md)):
  - **Fluxo mensal** (Relatórios → Fluxo mensal, `/reports/monthly-flow`): o mesmo quadro do DRE (blocos, linhas por grupo do plano de contas, contas embaixo, Resultado), mas pelo **mês do pagamento**. Os filtros e a exportação são os mesmos do DRE.
    - **O que conta:** as baixas e os recebimentos que valem (sem estornados nem Pix devolvidos), só nas contas bancárias que entram no fluxo de caixa, como o realizado do fluxo de caixa. A conta bancária desativada continua contando o que pagou quando estava ativa.
    - **O valor:** o da baixa. Acréscimo e desconto já estão nele.
    - **Com projeto:** a baixa entra na proporção da parte do projeto no título.
    - **Por que o mesmo quadro:** o pedido é "entradas e saídas por mês e por plano de contas, comparando meses". Com as mesmas linhas, o DRE e o fluxo mensal podem ser comparados lado a lado (competência × caixa).
  - **Recebimentos de projetos × ano** (Relatórios → Recebimentos × ano, `/reports/project-receipts`):
    - **As linhas e as colunas:** uma linha por projeto, uma coluna por mês do ano escolhido e a linha de total. O título sem projeto vai para "Sem projeto", no fim.
    - **O que conta:** a mesma regra do fluxo mensal, pelo dia do recebimento.
    - **Filtros:** ano (de 2000 a 2100; a tela oferece do próximo a cinco para trás) e empresa.
    - **Exportar Excel:** a mesma tabela, com a linha de total.
  - **Filtro favorito** (botão **Favoritos**):
    - **O que guarda:** os filtros, as colunas e as opções da tela com um nome. O mesmo nome troca o que estava. São até 20 por tela.
    - **Onde fica:** **só no navegador**, por pessoa e por tela (decisão do Bruno).
    - **Onde aparece:** Contas a pagar (filtros, aba, indicador, busca, ordenação, colunas e densidade), Contas a receber (filtros, indicador, busca e ordenação), Fluxo de caixa (Agrupar por), DRE e Fluxo mensal (empresa, unidade, projeto, centro de custo e Mostrar as contas) e Recebimentos × ano (empresa).
    - **As datas não entram:** o favorito vale para o período que estiver na tela, para "Despesas da Matriz" servir em qualquer mês.
    - **Favorito antigo ou mexido à mão:** é conferido contra o formato da tela, e o que não reconhece fica de fora.
  - As duas telas novas são bloqueáveis por pessoa (`fluxo-mensal` e `recebimentos-projetos`). **Falta da PF-76:** o previsto × realizado, que depende do orçamento do Connect.
- 2026-11-26 (**"Em breve" no menu e a largura dos relatórios**, pedidos do Bruno):
  - Fluxo de caixa, DRE, Fluxo mensal e Recebimentos × ano ficam "Em breve" no menu, como a Conferência bancária, e abrem pelo endereço (`/relatorios/fluxo-de-caixa`, `/relatorios/dre`, `/relatorios/fluxo-mensal` e `/relatorios/recebimentos-projetos`). O bloqueio por pessoa continua valendo.
  - As quatro telas ganham a moldura das outras (margem e largura máxima). Antes, a tabela por mês empurrava a página e cortava o Exportar Excel e as últimas colunas.
  - No DRE, no Fluxo mensal e nos Recebimentos, a coluna da linha fica parada ao rolar os meses para o lado, e o mês aparece curto ("jan/26"; o nome inteiro aparece ao passar o mouse).
- 2026-11-27 (**DRE com subtotais**, Bruno; [registro](../transcricoes/2026-11-27-dre-com-subtotais.md), [ADR 0030](../architecture/adr/0030-dre-com-linhas-fixas-ligadas-pelo-plano-de-contas.md)): substitui a regra de 25/11 de uma linha por grupo. O DRE mostra, por mês e no total, (+) **Receita operacional**, (−) **Impostos**, (=) **Receita líquida**, (−) **Custos dos serviços**, (=) **Lucro bruto**, (−) **Despesas com pessoal**, (−) **Despesas administrativas**, (=) **Resultado operacional**, (−) **Despesas bancárias**, (+) **Outras receitas** e (=) **Resultado do período**; embaixo de cada linha, os grupos dela (e as contas, em **Mostrar as contas**). A linha que subtrai mostra a despesa positiva. A conta entra na linha dela ou, sem linha própria, na do grupo. **Fora do resultado** aparece à parte, com o sinal do dinheiro. Conta sem linha entra em **(±) Sem linha do DRE**, que soma no resultado, com o aviso e o link para o plano de contas. Valor, competência, filtros e exclusões não mudaram. O Excel do DRE segue o mesmo quadro. O **fluxo mensal** continua por grupo, com Receitas, Despesas e Resultado, e nele nada fica de fora.
- 2026-11-27 (**DRE no menu**, Bruno; [registro](../transcricoes/2026-11-27-dre-com-subtotais.md)): o **DRE** volta a ser link em Relatórios. Fluxo de caixa, Fluxo mensal e Recebimentos × ano seguem "Em breve" no menu e abrem pelo endereço.
- 2026-11-30 (**abrir a linha no clique**, Bruno; [registro](../transcricoes/2026-11-30-dre-abrir-a-linha.md)): no DRE, o clique em qualquer ponto de uma linha (ou o botão no nome, pelo teclado) abre ou fecha o que está dentro dela: a **linha do DRE** (e o **Fora do resultado**) mostra ou esconde os grupos, e o **grupo** mostra ou esconde as contas, também no Fluxo mensal. A tela continua abrindo como antes, com os grupos à mostra e as contas fechadas. **Mostrar as contas** e **Esconder as contas** valem para o quadro todo e desfazem o que foi aberto ou fechado uma linha por vez. O favorito guarda só o botão das contas, e o Excel continua levando tudo. Subtotal e linha sem nada no período não abrem.
- 2026-11-30 (**DRE até o lucro líquido**, Bruno, com um exemplo de DRE; [registro](../transcricoes/2026-11-30-dre-lucro-liquido.md)): os nomes seguem o modelo pedido: (+) **Receita bruta**, (−) **Impostos sobre vendas**, (=) Receita líquida, (−) Custos dos serviços, (=) Lucro bruto, (−) Despesas com pessoal, (−) Despesas administrativas, (=) **Lucro operacional**, (−) **Despesas financeiras**, (+) Outras receitas, (−) **Imposto de renda e CSLL** (linha nova) e (=) **Lucro líquido** (negativo em vermelho). Pessoal e administrativas são as despesas operacionais do exemplo e seguem em linhas separadas. A linha nova começa vazia: quem separar o IRPJ e a CSLL no plano de contas escolhe **Linha do DRE → Imposto de renda e CSLL** (F3). Valor, competência, filtros e o fluxo mensal não mudaram.
- 2026-11-30 (**DRE em %**, Bruno; [registro](../transcricoes/2026-11-30-dre-em-porcentagem.md)): no DRE, cada valor (linha, subtotal, grupo, conta e total) mostra ao lado, separada por “ - ” (pedido do Bruno, no mesmo dia; antes ficava embaixo), a **% sobre a receita líquida** do mês, com uma casa; na coluna Total, sobre a receita líquida do período. A base é a receita líquida, a usual no DRE (o agente escolheu; o Bruno pode trocar pela receita bruta). Sem receita líquida positiva no mês, ou sem valor, não há %, e **Fora do resultado** também não tem. O **Excel** do DRE ganha uma coluna **%** depois de cada mês e do total. O fluxo mensal não muda.
- 2026-12-02 (**origem do projeto no relatório**, Bruno; [registro](../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md)): na lista de **Relatórios → Relatório do projeto**, o filtro **Origem** (Todas as origens, Do Connect, Do Financeiro) é o mesmo de Cadastros → Projetos. `GET /reports/projects` passa a mandar o `connectProjectId` de cada projeto (nulo no cadastrado aqui). Com busca ou filtro sem resultado, a lista diz "Nenhum projeto com essa busca ou esse filtro." Testes: `test_the_list_says_which_projects_came_from_the_connect` e `frontend/e2e/projetos-do-connect.spec.ts`.
- 2026-12-02 (**colunas que ordenam no DRE e no Fluxo mensal**, Bruno: "as tabelas têm que sempre ter colunas ordenadas"; [registro](../transcricoes/2026-12-01-plano-da-integracao-com-o-connect.md)): o clique no título da coluna (Linha, um mês ou Total) ordena **os grupos e as contas dentro de cada linha** (com Mostrar as contas, a maior despesa do grupo primeiro, por exemplo). **As linhas do relatório não saem do lugar**: o DRE é um demonstrativo, e receita, deduções, custos, despesas e os subtotais até o lucro líquido têm ordem certa; o título da coluna diz isso ao passar o mouse. O mesmo vale para os blocos do Fluxo mensal (receitas, despesas e o resultado). As outras tabelas de relatório (Relatório do projeto, Fluxo de caixa, Recebimentos × ano) ordenam as linhas inteiras; a linha de total fica sempre embaixo.
- 2026-12-08 (**a parte do projeto fecha na linha**, revisão da entrega da reunião de 04/12, [registro](../transcricoes/2026-12-04-revisao-e-testes-do-financeiro.md)): o **Relatório do projeto** e a lista de Contas a pagar filtrada pelo projeto usam a mesma conta para a parte de uma conta com rateio ([contas-a-pagar](contas-a-pagar.md), Ajustes de 08/12). O lançado e o pago continuam repartidos pelo valor de cada projeto no rateio, com o centavo que sobra no último. O **a pagar** passa a sair da conta do pendente feita com as partes (lançado + juros e multa − desconto das baixas − pago), e não de uma divisão própria: antes, numa conta de R$ 1.000,00 em 333,33 / 333,33 / 333,34 com baixa parcial, pago + a pagar podia dar 1 centavo a mais ou a menos que o lançado da linha. A soma dos projetos continua dando a conta.
- 2026-12-10 (**os outros relatórios**, Bruno; [registro](../transcricoes/2026-12-10-relatorios-no-menu-e-resultado-por-projeto.md)):
  - **Menu:** nenhum relatório fica mais "Em breve". **Fluxo de caixa**, **Fluxo mensal**, **Recebimentos × ano** e **Resultado por projeto** são links em Relatórios. O **Extrato × despesas** abre a Conferência bancária na aba **Extrato × sistema** (`/conferencia-bancaria?aba=diferenca`), que já é esse relatório. A aba da Conferência bancária agora fica no endereço (`?aba=`), e o menu marca o item da aba aberta. O bloqueio é o da Conferência bancária.
  - **Fluxo de caixa com empresa:** o filtro **Empresa** deixa só as contas bancárias e os títulos (a pagar e a receber) da empresa escolhida: o saldo inicial, o previsto, o realizado e a janela "Ver" do período. O Excel diz a empresa no título, e o favorito guarda a empresa com o Agrupar por. Empresa que não existe mais é recusada no Excel, como no DRE.
  - **Resultado por projeto** (Relatórios → Resultado por projeto, `GET /reports/project-result`, só lê): uma linha por projeto com **receita**, **custo**, **resultado** e **margem** (o resultado sobre a receita; sem receita, "—"). A receita vem de Contas a receber, e o custo, de Contas a pagar, com **a parte de cada projeto no rateio**. Só aparecem os projetos com receita ou custo no período.
    - **Competência e exclusões, como no DRE:** a competência do título (a conta a pagar sem competência usa o mês da emissão). Ficam de fora a provisão, a conta cancelada, substituída ou excluída e **o que o DRE deixa fora do resultado** (ativo, adiantamento, empréstimo, aporte: a linha do DRE da conta ou, sem ela, a do grupo). Sem isso, um adiantamento rateado no projeto contaria como custo e, depois, a prestação de contas contaria de novo.
    - **Valor líquido (Q39; Bruno, 10/12):** a receita e o custo usam o **valor líquido** das contas (com acréscimos, descontos e impostos), o mesmo das listas de Contas a pagar e a receber e do Relatório do projeto. A parte do projeto no rateio é a mesma conta do Relatório do projeto (o centavo que sobra fica com o último). Por isso o Resultado por projeto pode não bater com o DRE filtrado pelo projeto, que usa o principal: a diferença são os acréscimos, os descontos e os impostos das contas.
    - **Filtros:** período (até 24 meses), **empresa, unidade e cliente do cadastro do projeto** (confirmados pelo Bruno em 10/12) e **resultado** (com lucro ou com prejuízo). O projeto do Connect que ainda não tem unidade fica sem empresa e só aparece com Empresa = Todas, até alguém completar a unidade em Cadastros → Projetos. Quem vê só algumas empresas vê só os projetos delas e os sem empresa (ADR 0029, como no Relatório do projeto). O favorito guarda os filtros, sem as datas.
    - **Tabela:** Projeto, Empresa, Unidade, Cliente, Receita, Custo, Resultado e Margem, com a linha de total (a margem do total é a do total). Todas as colunas ordenam, e o resultado negativo fica em vermelho.
    - **Exportar Excel:** a mesma tabela, com o período e os filtros no título e a linha de total, com a margem.
    - **Bloqueável por pessoa:** tela `resultado-projeto`.
    - **Falta:** o **planejado** (custo por rubrica, planejado × realizado) e a **causa** do resultado negativo esperam o orçamento do Connect (Q40), como decidido em 25/11. Os filtros por gestora, por status do projeto e por mês de venda ou de execução também ficam para depois (o período, por competência, faz as vezes do mês por enquanto).
  - **Nomes:** no menu o item é **Extrato × despesas** (o nome do pedido de 21/10), e na Conferência bancária a aba continua **Extrato × sistema**. O título da tela continua "Financeiro - Conferência bancária".
- 2026-12-10 (**Início com o caixa de verdade**, Bruno, na revisão da interface; [registro](../transcricoes/2026-12-10-inicio-com-os-dados-reais.md)): o Início deixa os textos "Chega com…" e mostra os números que já existem, com as regras do Fluxo de caixa.
  - **A receber em aberto:** soma e quantidade dos títulos a receber em aberto, de todas as datas.
  - **Saldo nos bancos:** saldo de hoje das contas bancárias (saldo inicial mais os movimentos até hoje), com a quantidade de contas.
  - **Fluxo de caixa previsto:** Atrasadas e as próximas 4 semanas, com Entradas, Saídas (com a provisão) e Saldo previsto. O saldo começa no saldo dos bancos de hoje e soma entradas menos saídas de cada linha, como o saldo projetado do relatório. Todas as colunas ordenam, e o saldo negativo fica em vermelho.
  - **Tela bloqueada:** com Contas a receber bloqueada, o número A receber em aberto não aparece. Com o Fluxo de caixa bloqueado, saem o Saldo nos bancos e as colunas Entradas e Saldo previsto (ficam "—"). O servidor não manda esses valores, como nos avisos do Início ([acesso-e-auditoria](acesso-e-auditoria.md), Ajuste de 08/12).
  - **Escopo de empresa:** quem vê uma empresa só vê os títulos e as contas bancárias dela (ADR 0029).
