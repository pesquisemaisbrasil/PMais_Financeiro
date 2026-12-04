# 03/12/2026 · Reunião com o financeiro: conferência do Connect antes de Contas a pagar

- **Data:** 03/12/2026, 16h03 (19:03 UTC), online. A fonte são as **anotações automáticas do Gemini**, convertidas em `2026-12-03-anotacoes-do-gemini-bruta.md`, nesta pasta. O arquivo bruto não é versionado (`.gitignore`), por isso este registro.
- **Quem:** Bruna Palagano, do financeiro; João Paulo (PO); Bruno Conrado, do desenvolvimento; Gustavo Pasquini, na parte do Itaú.
- **O que foi:** o Bruno mostrou os primeiros testes da folha do Connect chegando a Contas a pagar ([registro de 03/12](2026-12-03-folha-do-connect-e-detalhes-da-baixa.md)) e os projetos do Connect em Cadastros, com o Completar cadastro. No fim, mostrou a leitura de uma planilha de incentivos de teste.
- **Como ler:**
  - é o **resumo do Gemini**, não a fala, e não tem minuto;
  - ficaram fora os nomes das supervisoras citadas como exemplo;
  - os trechos duvidosos estão marcados *(a confirmar)*.

## Pedidos e decisões

| # | Pedido / decisão | Quem faz | Situação |
|---|---|---|---|
| C1 | **Conferência dos lançamentos do Connect antes de Contas a pagar** (decisão alinhada). A Bruna se preocupou em perder o controle das notas e dos lançamentos errados se a conta fosse gerada direto, sem conferir. O João sugeriu um botão com a opção de pagar e anexar os comprovantes. A equipe preferiu uma etapa de aprovação antes. A Bruna propôs um **menu próprio no Financeiro**, e o João e o Bruno concordaram: ela confere os dados ali e anexa os comprovantes | Bruno | A fazer. Muda a folha de 03/12, que hoje cria a conta "Do Connect" sem conferência |
| C2 | **Quem lançou, na tela de aprovação:** um campo de detalhes com a pessoa que fez o lançamento (o Bruno citou supervisoras como exemplo), para o financeiro falar direto com ela. A Bruna: esse histórico simplifica a conversa do dia a dia para corrigir as pendências | Bruno | A fazer. O Connect não manda quem lançou cada entrevista (`GET /payables`); o detalhe do projeto traz só a supervisão (nome e quem é a responsável) |
| C3 | **Lançamento errado:** em vez de uma recusa automática com envio de e-mail, o financeiro fala direto com quem lançou (Bruna) | Financeiro | Muda a [Q66](../planning/perguntas-abertas.md), dada como decidida em 01/12: devolver itens ao Connect com um motivo |
| C4 | **Unidade e centro de custo do projeto:** a Bruna pediu que venham preenchidos desde a abertura do projeto, para quem lança não errar. O Bruno explicou que, depois de completar o cadastro uma vez, as contas do projeto herdam a unidade e o centro de custo. Ele mostrou o Completar cadastro com o código do projeto (PRJ-3, de teste) e outro número *(a confirmar: o Gemini escreveu "número do rock")* | — | Já é assim desde 04/12 (Completar cadastro). Vir preenchido do Connect na abertura do projeto depende do Connect *(a confirmar)* |
| C5 | **Incentivos:** os prazos mudam de projeto para projeto (CLT, toda sexta-feira, 10 dias). Os supervisores vão **subir a planilha de incentivos direto no Connect**, que separa os gastos por categoria. O João copia para o Connect a lógica do Carregar incentivos do Financeiro | João | Lado do Connect |
| C6 | **Orçamento previsto × realizado:** a Bruna quer cruzar o orçamento previsto do projeto com o que foi lançado em Contas a pagar | Bruno | Já planejado: orçamento no relatório (fase 3; [Q40](../planning/perguntas-abertas.md) e [Q67](../planning/perguntas-abertas.md)) |
| C7 | **Itaú:** o Bruno leu parte da documentação de pagamentos do Itaú (um arquivo de 1 página e outro de 64) e recomendou tratar o **SISPAG** com cautela, separado da integração com o Connect, para evitar erro no pagamento. João e Bruno conversam com o Marco para definir o processo | João e Bruno | Conversa com o Marco |
| C8 | **Testar a integração Connect × Financeiro** na reunião de sexta-feira (04/12) | A equipe | Marcado |

## O que muda no sistema

A reunião deixou três regras em aberto. Em 04/12, o agente perguntou e o Bruno escolheu:

- **O que se aprova:** "O lançamento inteiro". O financeiro aprova o projeto × data de uma vez. Se uma pessoa estiver errada, nada daquela data entra em Contas a pagar até o Connect corrigir.
- **O que não foi aprovado:** "Fica esperando". Continua na conferência como pendente, o financeiro fala com quem lançou, e a correção feita no Connect atualiza a linha sozinha. Nada é escrito no Connect, e a devolução da Q66 sai.
- **Quem lançou:** "Só a supervisão". A conferência mostra a supervisão do projeto que o Connect já manda (nome e quem é a responsável), sem pedir ao Connect um campo com quem lançou cada entrevista.

O agente perguntou também quando começar. O Bruno escolheu começar o código depois do commit da fase 3 (planilha do banco), que estava em verificação na mesma pasta.

Ficou registrado no [spec de Contas a pagar](../specs/contas-a-pagar.md#ajustes) (Ajuste de 04/12) e na [Q66](../planning/perguntas-abertas.md).
