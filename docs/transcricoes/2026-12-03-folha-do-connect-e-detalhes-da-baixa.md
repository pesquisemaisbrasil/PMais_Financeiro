# 03/12/2026 · Folha do Connect em Contas a pagar e detalhes da baixa

Conversa do Bruno com o agente, com o Connect e o Financeiro rodando na máquina dele ([guia](../operations/testar-com-o-connect-local.md)). O Bruno mostrou o projeto de teste do Connect (PRJ-3) com 9 entrevistas lançadas para 3 pessoas (R$ 198,00) e os gastos do orçamento (Incentivos R$ 250 + R$ 1.550; Fornecedores R$ 350).

> "Esses gastos lançados do connect desde folha até a parte de de gastso de incnetivos e de fonecedores, eu quer ver como eles viriam par ao meu contas a receber"
>
> "Contas a pahgar quero dizer"

O agente leu o Connect, só leitura, e mostrou que nada daquilo chegava ao Contas a pagar:

- a **folha** vem do Connect item por item (pessoa, valor, vencimento), mas o lançamento agrupado "Do Connect" ainda não existia ([ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md) o deixava para a virada);
- os **gastos do orçamento** chegam só como o total gasto de cada item, sem descrição nem autor, e o Financeiro só lê (F21). O incentivo continua entrando pela planilha, e o fornecedor, pela conta lançada à mão.

> "Certo vamos fazer isso , eu preciso que pelo menos a folha venha do connect por enquanto"

O agente perguntou três regras. O Bruno escolheu:

- **Plano de contas:** toda folha do Connect no **006.047 Ps_Entrevistador**.
- **Forma de pagamento:** "Me pergunte ao final". Até a resposta, PIX (Q73).
- **Projeto sem unidade ou centro de custo em Cadastros:** a folha **espera** o financeiro completar o cadastro.

No meio do trabalho, sobre a aba Baixas de uma conta paga (print da "Folha de pagamento" importada do relatório):

> "Outra coisa eu preiso que ue possa ver detalhes da baixa"

Perguntado o que falta na baixa, que já mostrava valor, data, conta, forma, juros, desconto, ID da transação e observação, o Bruno escolheu só **quem deu a baixa e quando**.
