# 09/12/2026 · Passeio para quem é novo, tabela de Acessos, menu e Relatório do projeto

Quatro pedidos do Bruno, com prints, depois da revisão da integração com o Connect.

## Relatório do projeto: sem o aviso, com a Origem no canto

> "Pode tirar esse aviso de "Cada projeto mostra tudo o que já foi lançado nele, de qualquer data." e colocar o filtro de origem ali no canto"

A lista de projetos do Relatório do projeto não mostra mais esse aviso, e o filtro **Origem** fica sozinho no canto da barra.

## Conhecer o sistema só para quem é novo

> "o conhecer o sistema tem que ser para todo primeiro acesso de cada usuario, e dai tem que se estender para todas as telas conforme ele for navegando e abrindo elas também"

E logo depois:

> "Não e em todo primeiro acesso e apenas ao primeiro acesso de novos usuarios"

O que foi feito ([ADR 0014, ajuste de 09/12](../architecture/adr/0014-passeio-de-introducao-com-driver-js.md), migration `f2a4c6e8b0d3`):

- quem é novo vê o passeio geral no primeiro acesso, e o de cada tela na primeira vez que abre a tela;
- o "já vi" fica no usuário, no servidor: vale uma vez por pessoa em qualquer computador;
- quem já usava o sistema fica com "já viu todos" e não vê nada abrir sozinho;
- Acessos, Demandas e Solicitações ganharam passeio próprio.

## Acessos: a tabela perdeu a formatação

> "Eu defini um nivel de acesso para teste e ele perdeu a formatação"

No print, a lista longa de telas bloqueadas alargava a coluna. A tabela passava da largura da tela, e os botões Nível, Telas, Senha e Empresas ficavam empilhados. Agora a lista quebra a linha, os botões ficam lado a lado e a tabela cabe na tela.

## Menu: módulo sem nenhuma tela liberada some

> "se o usuario não tiver acesso a nenhuma tela do modulo, ele não pode aparecer, exemplo se ele nao tiver acesso a nenhuma parte do relatorio não precisa mostrar o modulo"

No print, Relatórios aparecia só com os itens "Em breve". Agora o grupo do menu só aparece se a pessoa abre pelo menos uma tela dele: os itens "Em breve" não contam.
