# 03/12/2026 · Fase 1 da integração: adiantamento na baixa

Depois de abrir o PR da folha do Connect (#19), o Bruno pediu para seguir:

> "Vamos seguir então, vamos fechar a entrega e começar as proximas já"

A fase 1 do plano do Connect ([registro de 01/12](2026-12-01-plano-da-integracao-com-o-connect.md), [ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)) é o **adiantamento na baixa**. A Q63 já estava decidida: o adiantamento é **a pagar** no Connect, o Financeiro o paga na mesma baixa das entrevistas da mesma pessoa e do mesmo projeto (`advanceIds`), e o saldo por pessoa (`/balances`) aparece na tela de pagamento.

O agente perguntou as duas regras que faltavam. O Bruno escolheu as opções recomendadas:

- **Onde o adiantamento entra na fila do comprovante Pix:** "Junto, pela data". O adiantamento e as entrevistas ficam numa fila só, do lançamento mais antigo para o mais novo, e o Pix leva o menor bloco cuja soma dá exatamente o valor. Exemplo dado na pergunta: com um adiantamento de R$ 105 lançado antes das entrevistas, um Pix de R$ 105 paga só o adiantamento e um de R$ 145 paga o adiantamento e uma entrevista de R$ 40. O Pix que não fecha vai para revisão, como hoje.
- **O adiantamento na conta "Do Connect":** "Sim, linha da pessoa". Ele entra na conta do vencimento do adiantamento, como uma linha "Adiantamento" da pessoa. O total da conta e a planilha do banco já incluem o valor.

A Vivi, dona da Q63, pode conferir a parte do financeiro.

## Onde está

- [Spec de comprovantes e baixa](../specs/comprovantes-e-baixa.md), [spec de Contas a pagar](../specs/contas-a-pagar.md) e [spec da integração](../specs/integracao-com-o-connect.md), Ajustes de 03/12.
- [Roadmap](../planning/roadmap.md), entrada de 03/12, com o roteiro para testar.
