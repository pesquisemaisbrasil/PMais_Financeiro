# 09/12/2026 · Atualização também às 12h30 e o grupo Despesas Veículos

Dois pedidos do Bruno feitos durante a entrega da Conferência do Connect.

## Atualização automática também às 12h30

> "E eu quero o seguinte no chrom eu quero que você adicione mais um horario de deploy além das 22, eu quero um 12:30 também"

O cron do servidor roda a atualização automática todo dia às 12h30 e às 22h ([ADR 0026, atualização de 09/12](../architecture/adr/0026-banco-local-no-servidor-e-atualizacao-as-22h.md)). Às 22h ninguém está lançando, mas às 12h30 a equipe pode estar. Para a volta automática não perder lançamentos, o `make atualizar` passa a parar o Caddy e a API antes do backup e a gerar as imagens novas antes de subir qualquer parte. O custo é o Financeiro fora do ar por alguns minutos, só nos dias com versão nova (decisão técnica do agente, registrada no ADR).

## Grupo Despesas Veículos no plano de contas

O Bruno mandou o print de uma mensagem de WhatsApp (11:06):

> "Mas se vocês acharem que e melhor, da para criar uma nova e colocar tudo dentro dela.
> Exemplo:
> "Despesas Veículos "
> -IPVA
> -Licenciamento
> -Multas"

E pediu:

> "Preciso que vocë crie e einclua tambe[em uma nova categoria chamada assim: como est[a no print Chamada "Despesas Veículos" e coloque aqeleas dentro"

O que foi feito (migration `d9e1f3a5c7b9`, [cadastros-e-dimensoes](../specs/cadastros-e-dimensoes.md), Ajuste de 09/12):

- o grupo **015 Despesas Veículos** entra no plano de contas, na linha **Despesas administrativas** do DRE;
- o **IPVA** do sistema antigo (013.012 "Imposto - IPVA", em Despesas Administrativas - Impostos) muda para o grupo novo como **015.001**, com o mesmo nome. É a mesma conta, e o que foi lançado nela vai junto. O nome fica o de lá porque a importação do relatório do sistema antigo acha a conta pelo nome (achado da revisão de código);
- **015.002 Licenciamento** e **015.003 Multas** são contas novas;
- ficam onde estão "012.007 Juros/ Multas - Pagamentos em Atraso", que são multas de atraso do banco e não de veículo, e "012.009 Financiamento de Veiculo", em Despesas bancárias. A Vivi decide se o financiamento também vai para o grupo novo (F3).
