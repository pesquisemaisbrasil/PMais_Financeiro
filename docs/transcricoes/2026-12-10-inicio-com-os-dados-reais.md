# 10/12/2026 · Início com os dados reais

Pedido do Bruno, ao revisar a interface do projeto:

> "eu falo com cara de IA relacionado ao projeto, o front em si, também questões de UI e UX"

Na revisão, o Início ainda mostrava "Chega com Contas a receber" e "Chega com a Conferência do banco" nos números A receber em aberto e Saldo nos bancos, e as colunas Entradas e Saldo previsto do fluxo de caixa ficavam vazias. As duas telas já existem. Em Notas e RPA, o número Notas do portal e o cartão da Conferência de notas recebidas diziam "em breve".

Das melhorias propostas, o Bruno escolheu só esta: **"Início com os dados reais"**. Os textos, o visual e as cores ficam como estão.

O que foi feito (Ajuste de 10/12 do [spec de relatórios](../specs/relatorios-e-analises.md) e do [spec de documentos fiscais](../specs/documentos-fiscais.md)):

- O Início mostra o a receber em aberto, o saldo nos bancos e, no fluxo de caixa previsto, as entradas e o saldo de cada semana, com as regras do Fluxo de caixa.
- Quem tem Contas a receber ou o Fluxo de caixa bloqueado não recebe esses números.
- Em Notas e RPA saem o número Notas do portal e o cartão da conferência das notas. Eles voltam com a PF-68.
