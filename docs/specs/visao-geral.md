# Spec: Visão geral do Financeiro

Ponto de entrada para quem (pessoa ou agente) vai construir o **Financeiro**. Leia inteiro, junto com [handoff/01](../handoff/01-visao-escopo-e-decisoes.md) (decisões técnicas e a fronteira com o Connect) e o [registro da reunião de 21/10](../transcricoes/2026-10-21-processo-de-reconciliacao-e-lancamento.md) (escopo).

## O que é

O **Financeiro** é o sistema financeiro da Pesquise+. É **separado** do P+ Connect, com repositório, deploy, banco e MinIO próprios, e **substitui o SGE4B**. Na reunião de 21/10, o SGE4B foi descrito como "só um controle, tipo um caixa", sem integração com o banco [Reunião 21/10 4:27–4:49].

É construído **em módulos**, cada um validado com a equipe do financeiro antes de entrar em uso [Reunião 21/10 45:23–46:21, 48:29–48:46]:

| Módulo | O que entrega |
|---|---|
| 1. Pagamento de entrevistadores | Tira do Connect a planilha, o comprovante Pix, a conciliação e a baixa ([plano do handoff](../handoff/11-plano-de-implementacao.md)) |
| 2. Cadastros, papéis e migração | Fornecedores, clientes, categorias, centros de custo; importação das 11 bases do SGE4B |
| 3. Contas a pagar e a receber | Lançamento, rateio, lançamento agrupado com itens, ações em lote, baixas, recorrência, NF/RPA |
| 4. Projetos, orçamento e provisionamento | Projeto e orçamento por categoria vindos do Connect; provisão que vira real; teto com autorização |
| 5. Folha de campo e pagamento em lote | Folha por data de pagamento, lote Pix; etapa 2: envio direto ao Itaú |
| 6. Conciliação bancária | Extrato linha a linha, classificação, voltas, fechamento para a contabilidade |
| 7. Relatórios e fluxo de caixa | Fluxo de caixa com provisões, por data de baixa, DRE, resultado por projeto |

Antes de cada módulo, um **protótipo rápido** valida as telas e as regras com o financeiro. Só depois o módulo é construído na arquitetura do [handoff](../handoff/README.md) [Reunião 21/10 45:39–46:21]. A ordem e o estado estão em [planning/roadmap](../planning/roadmap.md).

## Quem usa

| Papel | No Financeiro |
|---|---|
| `financeiro` | Contas a pagar (lançamentos, folhas, incentivos, baixas), contas a receber, conciliação, fechamento, planilha e comprovantes. O pagamento de entrevistadores **chega sozinho como lançamento de Contas a pagar**, depois de aprovado na Conferência do Connect (desde 08/12), e lá ficam planilha, comprovantes e NF [Kickoff 03/11 8:26–13:23] |
| `admin` | Tudo, mais usuários, contas de serviço, auditoria e **autorização de gasto acima do orçamento** |
| Supervisor | **Não entra** (Q1). Lança entrevistas no Connect e sobe NF lá |
| Entrevistador | **Não entra.** No Connect: escolhe NF ou RPA, sobe a NF e vê "Pago em dd/mm" |

Outros papéis (direção, gestora de projeto, comercial, auditor): [papeis-e-escopo-ampliados](papeis-e-escopo-ampliados.md), pendência F11.

## Fronteira com o Connect

| Dado | Dono | O Financeiro… |
|---|---|---|
| Pessoas, CPF (hash), chave Pix (cifrada), **modelo fiscal (NF/RPA) e NF enviada** | Connect | **não copia**. Lê pela API; a chave completa só ao gerar a planilha, com auditoria nos dois lados |
| Projetos, valor por entrevista, prazo, **orçamento por categoria** | Connect | lê pela API, guarda espelho mínimo e cria as provisões |
| **Contrato por projeto (ZapSign)** e **guarda temporária da NF do entrevistador** (6 meses, por projeto) | Connect | não participa; recebe só o status da NF. Sem contrato assinado o supervisor não lança entrevistas |
| Entrevistas lançadas | Connect | guarda o espelho mínimo por id (`payable_items`) |
| Status "pago" da entrevista | Connect | **pede** a baixa (`POST /payments`, idempotente) |
| Lotes, comprovantes, conciliação, contas a pagar/receber, extrato, documentos fiscais de fornecedores, relatórios | **Financeiro** | — |

**Regra de ouro:** o Financeiro nunca lê nem escreve no banco ou no MinIO do Connect. Tudo passa pela API ([integracao-com-o-connect](integracao-com-o-connect.md)). O que a reunião de 21/10 pôs no Connect (categorias do orçamento, modelo fiscal, envio de NF) exige ampliar o contrato `v1` (pendência N4).

## Regras de produto que valem para tudo

As de 1 a 10 são decisões do [handoff/01](../handoff/01-visao-escopo-e-decisoes.md); as de 11 a 13 vêm da reunião de 21/10. Não reabrir sem nova decisão do PO.

1. **O comprovante dá baixa, não cria entrevista.**
2. **Valor exato:** Pix = soma dos itens pagos. Não existe resto; se não fecha, é divergência e vai para revisão humana.
3. **Orçamento é teto, e quem controla é o Connect.** Para entrevistas, é teto duro no lançamento. Nas outras categorias, o lançamento acima fica aguardando a autorização de um administrador.
4. **Nada é pago sem confirmação humana.**
5. **O PDF do comprovante Pix do entrevistador não é guardado.** A NF do entrevistador fica 6 meses no Connect e 5 anos na rede da empresa; as notas de fornecedores seguem em [documentos-fiscais](documentos-fiscais.md).
6. **Quem recebeu sem estar no projeto** gera alerta e nunca é pago automaticamente.
7. **Chave Pix mascarada** em toda tela; completa só na planilha e no lote, que são auditados.
8. **CPF nunca aparece:** só existe como hash, no Connect.
9. **Dinheiro é `Decimal`** e trafega como string `"40.00"`; datas de negócio no fuso de São Paulo.
10. **Casamento da chave Pix é feito pelo Connect** (`pix-key-matches`).
11. **Todo pagamento tem documento fiscal ou "sem documento" com motivo.** A NF do entrevistador sobe no Connect, mas **não bloqueia o pagamento**: "NF pendente" é só aviso (decisão do PO em 28/10/2026).
12. **Data de baixa é a data em que o dinheiro saiu.** Relatório de pagos e fluxo de caixa usam a data de baixa, para bater com o extrato.
13. **Nada é digitado duas vezes:** projeto, orçamento e entrevistas vêm do Connect; planilha de folha ou incentivo é importada, não redigitada.

## Fora do escopo agora

- Telefonia e consumo digital, atribuição de produção, calculadora de orçamento e evidências/OCR: em [futuro/](futuro/README.md).
- App mobile.
- Emissão de NF pela Pesquise+ e obrigações fiscais (SPED, impostos). O RPA é emitido pela contabilidade.

## Ajustes

- 2026-10-20: primeira versão dos specs, a partir do levantamento do SGE4B, do relatório SWOT e das entrevistas com a gestão operacional.
- 2026-10-21: alinhado ao handoff; escopo amplo movido para `futuro/` ([histórico](../planning/historico/2026-10-21-alinhamento-specs-com-handoff.md)).
- 2026-10-21: reunião com o financeiro. O escopo amplo volta, organizado em módulos, e entram NF/RPA, provisionamento, rateio, ações em lote, voltas e integração com o Itaú (etapa 2) ([histórico](../planning/historico/2026-10-21-reuniao-financeiro-escopo-em-modulos.md)).
- 2026-10-28: a NF do entrevistador deixa de ser obrigatória para pagar; "NF pendente" é só aviso (regra de produto 11). Decisão do PO em 28/10/2026 ([documentos-fiscais](documentos-fiscais.md)).
- 2026-11-03: kickoff com o financeiro. **Onde se paga entrevistador:** no lançamento agrupado em Contas a pagar (um por projeto × data), que chega do Connect; a tela por projeto vira relatório. Incentivo entra por planilha importada, dividido por data de pagamento ([kickoff com o financeiro](../transcricoes/2026-11-03-kickoff-com-o-financeiro.md), K1 a K9).
- 2026-11-16 (menu e título das telas): o menu lateral marca sempre a página em que a pessoa está (azul cheio) e a seção dela (fundo azul claro, com o grupo aberto ou recolhido), e o título de cada tela do menu diz a seção e a página ("Financeiro - Contas a pagar", "Cadastros - Fornecedores"). Antes, na versão de demonstração, nenhuma página ficava marcada, porque o endereço vem com barra no fim. Pedido do Bruno.
- 2026-11-23 (abas de telas): abas como no VS Code, abaixo da busca geral. Duplo clique numa tela do menu abre a tela noutra aba; o clique simples (e qualquer outro link) troca a tela da aba atual. Uma aba por tela: tela já aberta só vai para a aba dela. Cada aba guarda o que a pessoa fez até ser fechada; a lista de abas volta depois do F5, mas cada tela recomeça do zero. A última aba não fecha, e com uma tela só a fileira de abas não aparece. Pedido do Bruno ([transcrição](../transcricoes/2026-11-23-abas-como-no-vs-code.md), [ADR 0025](../architecture/adr/0025-abas-de-telas-com-activity.md), Q62).
- 2026-11-23 (abas e janelas): uma janela aberta numa aba (editar conta, nova conta, filtros) fica guardada nela com o que foi digitado: dá para trocar de aba com a janela aberta e voltar a ela depois. Com duas ou mais abas, a fileira fica presa no alto e as janelas abrem abaixo dela. Pedido do Bruno ([ADR 0025](../architecture/adr/0025-abas-de-telas-com-activity.md)).
- 2026-11-24 (faixa do alto): as abas e a busca dividem uma faixa com a altura do cabeçalho do logo no menu, e a linha de baixo dela continua a do logo, de ponta a ponta. As abas ficam à esquerda, encostadas na linha; a busca fica recolhida à direita e abre com Ctrl+K ou com o clique na lupa. Pedido do Bruno.
- 2026-11-24 (**menu**): Conferência bancária e Divergências aparecem como "Em breve" no menu, sem link; as telas abrem pelo endereço, como a de Incentivos. Pedido do Bruno.
- 2026-11-27 (**abas, reunião de 26/11**; [transcrição](../transcricoes/2026-11-26-reuniao-de-testes-com-o-financeiro.md), R8 e R4): o duplo clique no menu numa tela **já aberta** abre **outra aba dela**, para deixar outubro numa aba e novembro na outra. Com a mesma tela em mais de uma aba, cada uma mostra a posição dela na fileira, "Contas a pagar (1)" e "Contas a pagar (2)". A pessoa fecha a que quiser, e a numeração acompanha: sobrando uma, ela fica sem número (o Bruno pediu ao validar). A cópia vai no endereço (`?copia=2`), e cada aba tem a sua chave (`tabKey`). O clique simples continua indo para a primeira aba da tela. Depois do F5, as telas de Contas a pagar e a receber voltam como a pessoa deixou (dia, filtros, busca, ordem), cada aba com a sua lembrança. Fechar a aba esquece a lembrança dela. Atualiza a [ADR 0025](../architecture/adr/0025-abas-de-telas-com-activity.md), que tinha uma aba por tela.
- 2026-11-30 (**atalho do menu**, Bruno; [registro](../transcricoes/2026-11-30-atalho-do-menu.md)): **Ctrl+B** (⌘B no Mac) recolhe e abre o menu lateral em qualquer tela, como o botão ao lado do logo, e a escolha continua depois de recarregar. O botão mostra o atalho ao passar o mouse. Com Shift ou Alt o atalho fica com o navegador.
- 2026-11-30 (**menu**): **Divergências** (com o resolver) e **Conferência bancária** voltaram a ser links no menu. Pedido do Bruno ([registro](../transcricoes/2026-11-30-conferencia-e-divergencias.md)).
