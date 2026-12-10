# Próximos passos

**Posição em 27/11/2026** (pedidos da reunião de testes de 26/11 feitos; ver o [roadmap](roadmap.md)). Desde 30/11 o trabalho vai na `homolog` e chega à `development` por um PR, com o merge do Bruno ([regra 6](../../AGENTS.md)). A `development` é a versão do servidor local, que se atualiza sozinha às 22h. Merge na `main` só com o João. A fonte do que está aberto é o Jira (projeto PF); este documento explica a ordem e o porquê. Decisões de produto continuam em [perguntas-abertas](perguntas-abertas.md), e o que foi construído e como testar está no [roadmap](roadmap.md).

## Onde estamos

| Área | Estado |
|---|---|
| Login (senha, autenticador, códigos de recuperação, computador liberado, senha inicial de primeiro acesso) | Entregue. A tela oferece só e-mail e senha; o Google e a Microsoft estão desligados até as contas da empresa existirem |
| Contas a pagar e a receber | Entregue, com importação do sistema antigo, acréscimos, descontos e impostos, recorrência, baixa e recebimento, busca e exportação com o número da conta |
| Cadastros | Entregue, com as listas e os campos do SGE4B |
| Comprovantes e baixa | Entregue com o Connect simulado. O Connect entregou tudo em 30/11; o Financeiro segue o plano em fases ([ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)): a fase 0 (contrato) e a leitura do Connect de produção estão prontas, com a escrita travada até a virada |
| Conferência bancária | Entregue (importar extrato, conciliar com a linha ao lado e aceitar sugestões em lote, extrato × sistema exportável, saldo do mês, fechamento). No menu desde 30/11, a pedido do Bruno; a validação da Vivi ainda falta |
| Divergências | No menu desde 30/11, com **Marcar como resolvida**. Desde 03/12 (fase 2) mostra também a diferença da conferência diária com o Connect |
| Relatórios | Relatório do projeto, Fluxo de caixa e DRE (25/11); **Fluxo mensal**, **Recebimentos × ano** e os **favoritos** nas listas e nos relatórios (26/11). Desde 10/12 os sete relatórios estão no menu, o Fluxo de caixa filtra por empresa e o **Resultado por projeto** mostra receita, custo, resultado e margem. Faltam o planejado e a causa no Resultado por projeto e o previsto × realizado, que esperam o orçamento do Connect (Q40) |
| Notas e RPA | **NF pendente** (com Registrar NF) e **RPA do mês** (26/11), com o INSS em Cadastros. Faltam a conferência das notas do portal (arquivo de exemplo), o status da NF vindo do Connect e o CPF/PIS para o RPA (Q15) |
| Servidor local | Pronto para o João instalar com `make subir-projeto` e o pacote do banco local ([DEPLOY.md](../../DEPLOY.md), [ADR 0026](../architecture/adr/0026-banco-local-no-servidor-e-atualizacao-as-22h.md)) |
| Dados reais | Importados do SGE4B só na máquina do Bruno; vão para o servidor no pacote do banco |

## O que depende de outra pessoa

| # | O que | Quem | Destrava | Jira |
|---|---|---|---|---|
| 1 | **Instalar o servidor** com o pacote do banco local (o Bruno entrega o pacote por um canal seguro) | João | A equipe usar o Financeiro com os dados reais | — |
| 2 | **Datas e responsáveis das entregas do Connect** ([entregas-do-connect](../specs/entregas-do-connect.md)) e a conta `financeiro-dev` | João e o time do Connect | Pagar de verdade, Notas e RPA, adiantamento, o orçamento dos relatórios | PF-58, PF-77, PF-81 |
| 3 | **Repositório e demonstração públicos?** (Q47) | João | Fechar ou manter o repositório | PF-78 |
| 4 | **Conta `financeiro-prod` no Connect**, por enquanto só com os escopos de leitura (`projects:read,payables:read,interviewers:read,events:read`; os de escrita na virada), com o segredo direto no `deploy/.env` do servidor, e depois o destino do webhook (`webhook-set --url http://financeiro-prod-api:8000/integrations/v1/connect-events`, quando a fase 2 estiver no servidor), com o segredo em `CONNECT_WEBHOOK_SECRET` e `CONNECT_FEED_SECONDS=300` ([DEPLOY.md](../../DEPLOY.md)) | João | Rodar `make conferir-connect` em produção e, depois, receber os eventos | — |
| 5 | **Perguntas da Conferência bancária** (Q44, Q45, Q46) e um extrato de exemplo sem dado real | Vivi | A validação da tela; o teto da conciliação | PF-79, PF-70 |
| 6 | **LGPD:** prazos de guarda (Q26, Q36), o PDF do comprovante (Q19), a chave Pix (Q22) | DPO | Ligar a limpeza dos registros de login; guardar ou não o PDF | PF-80 |
| 7 | **Verificação em duas etapas** obrigatória nas contas da empresa, se o Google e a Microsoft voltarem | João | O login por SSO | PF-51 |
| 8 | **Validação das telas** de Contas a receber, Fluxo de caixa e DRE, e o vínculo das contas com as linhas do DRE | Vivi | Fechar a PF-65 e a parte do DRE | PF-65, PF-76 |
| 9 | **Quem vê quais empresas** (Q65): o admin já escolhe em Acessos | Vivi | Configurar o acesso de cada pessoa no servidor | — |
| 9b | **Evento na criação de projeto** no Connect (`project.changed` ou `project.created` no outbox da integração): hoje só a busca periódica traz o projeto novo | Time do Connect (João) | O projeto novo aparecer na hora, sem esperar a busca | — |
| 10 | **Confirmar no PR da integração** as decisões que os docs do Connect dão como tomadas (Q4, Q63 e Q66) e a ordem das fases | João | Seguir com as fases 1 a 6 sem refazer | — |
| 11 | **Começar a usar só o sistema novo** (Q68): zerar e importar de novo, ou completar as baixas | Bruno, João e Marco | Atualizar os dados desde 23/11 e a equipe largar o sistema antigo | — |

## O que dá para fazer sem esperar ninguém

0. **Integração com o Connect, fases 1 a 6** (ordem do plano do Connect, [ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)): 1 adiantamento na baixa (`advanceIds`, saldo por pessoa); 2 webhook, feed a cada 5 min e conferência diária (código em 03/12, [ADR 0032](../architecture/adr/0032-eventos-do-connect-aviso-guardado-e-conferencia-em-divergencias.md); na `development` desde 04/12, PR #21); 3 orçamento, ROC e situação do projeto, diária, NF pendente e chave trocada (feita em 04/12; o orçamento do relatório espera a Q40, e a etiqueta "Diária", uma tela que liste os itens); 4 desfazer baixa (feita em 07/12, PR #25); 5 registro das chamadas e roteiro da virada (feita em 07/12, [virada-do-connect.md](../operations/virada-do-connect.md)); 6 cliente e datas do projeto (feitos em 04/12); a empresa saiu, porque o Connect tirou o campo (04/12), e a devolução do lançamento não vai existir: nada é escrito no Connect além da baixa e do desfazer baixa (Q66, decisão de 04/12). **Condição da virada, fora do plano do Connect:** a planilha de pagamentos com a chave completa (feita em 04/12 na fase 3, pela folha com chave do Connect, só em memória: [spec](../specs/pagamentos-a-pagar.md#ajustes)). O lançamento do Connect virar conta a pagar (lançamento agrupado) foi antecipado em 03/12 ([Ajuste do spec](../specs/contas-a-pagar.md#ajustes)), só com leitura.
1. **Notas e RPA, a conferência das notas do portal** (PF-68): importar o arquivo exportado do portal, quando o Bruno mandar um (fica em `importar/`, fora do git; os testes usam dados inventados).
2. **Débitos pequenos:** os anexos ainda não têm antivírus nem a rotina de troca da `FILES_MASTER_KEY`.

## Riscos e limites que precisam ficar à vista

- **Sem o Connect, ninguém é pago de verdade pelo Financeiro.** A tela de comprovantes funciona com o Connect simulado.
- **As chaves do pacote do banco** (`ENCRYPTION_KEY`, `PIX_SECRET_KEY` e `FILES_MASTER_KEY`) abrem o autenticador, a busca por chave Pix e os anexos. Perdê-las perde esses dados; o pacote vai por canal seguro e a cópia do `deploy/.env` fica num cofre fora do servidor.
- **O DRE** tem linhas fixas com subtotais, ligadas pelo plano de contas (rascunho de 27/11), e usa o valor principal dos títulos: a Vivi confere o vínculo (F3).
- **Dado pessoal:** nada de PDF, planilha, dump ou `.env` reais no repositório; chave Pix nunca copiada do Connect; CPF nunca guardado.
