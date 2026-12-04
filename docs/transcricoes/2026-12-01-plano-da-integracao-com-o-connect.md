# 01/12/2026 · Plano da integração com o P+ Connect

O Bruno mandou ao agente os quatro documentos que o time do Connect publicou em 30/11 (repositório do Connect, branch `develop`):

- `docs/integracao/plano-de-implementacao.md`: as fases do que falta do lado do Financeiro;
- `docs/integracao/contrato-api.md`: o contrato, com a seção 4.1.1 (campos novos do projeto) e a 4.10 (devolução);
- `docs/integracao/guia-financeiro-bruno.md`: rede, credenciais, webhook e erros;
- `contract/v1/`: os exemplos JSON de cada rota, erro e evento.

> "Eu quero que você leia esses arquivos (...) E daí eu quero que você planeje como vamos fazer essa integração."

O agente leu tudo e comparou com o nosso código e os nossos docs. Três decisões que os docs do Connect dão como tomadas pelo PO ainda estavam abertas aqui: a Q4 (desfazer baixa), a Q63 (adiantamento) e a Q66 (conferir e devolver o lançamento). O agente perguntou como seguir, e o Bruno escolheu:

- **Q4, Q63 e Q66: tratar como decididas**, com a fonte nos docs do Connect. O João confirma no PR.
  - **Q4:** a baixa feita pela integração pode ser desfeita (decisão do PO de 05/11). Os motivos são só dois, `bank_reversal` (o banco devolveu o Pix) e `wrong_match` (baixa na pessoa ou nas entrevistas erradas). O "aprovado por" é opcional. O lote confirmado por comprovante dentro do Connect continua sem cancelamento.
  - **Q63:** o adiantamento é **a pagar** no Connect (ADR 0041 de lá, 25/11). O Financeiro o paga com a mesma baixa, mandando `advanceIds` junto das entrevistas da mesma pessoa e do mesmo projeto. Fica superado o "nunca pagar o adiantamento pela integração" do relatório de 19/11.
  - **Q66:** o financeiro confere o lançamento antes de pagar e pode **devolver** itens à equipe do Connect com um motivo (`POST /payables/returns`, decisão de 30/11). Aprovar é só do Financeiro e não avisa o Connect. Sobre a NF repetida, o Connect já recusa a mesma nota no envio, e o Financeiro confere número e valor na conciliação. A data de pagamento pode ser trocada do lado do Financeiro, sem escrever no Connect.
- **Ordem das fases: a do Connect**, de 0 a 6:
  - 0, base do contrato;
  - 1, adiantamento na baixa;
  - 2, eventos;
  - 3, orçamento, situação fiscal e diária;
  - 4, desfazer baixa;
  - 5, operação;
  - 6, campos novos e devolução.

  Duas coisas que o plano do Connect supõe e que ainda não temos ficam registradas como **condição da virada**: o lançamento do Connect virar conta a pagar (lançamento agrupado) e a planilha com a chave Pix completa.
- **Enviar primeiro as telas de 30/11** (Conferência bancária e Divergências), que estavam prontas e sem commit.
- **Ambiente:**

  > "Eu quero testar a conexão real com o connect em prod, porém essa implementação do lado do connect será feita hoje ainda, mas eu já gostaria de nós prepararmos e testarmos se possível."

  O agente propôs, e o plano aprovado tem, o teste **só de leitura**:
  - a escrita no Connect fica travada até a virada (`CONNECT_WRITES_ENABLED`);
  - o `make conferir-connect` lê e confere o contrato sem gravar nada e sem mostrar dado pessoal;
  - a API entra na rede interna `pmais-integracao-prod` com o nome `financeiro-prod-api`.

## Onde está

- [ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md).
- Spec [integracao-com-o-connect](../specs/integracao-com-o-connect.md) e [entregas-do-connect](../specs/entregas-do-connect.md), nos Ajustes de 01/12.
- Perguntas Q4, Q63 e Q66 em [perguntas-abertas](../planning/perguntas-abertas.md), seção Decididas.
- [Roadmap](../planning/roadmap.md) e [próximos passos](../planning/proximos-passos.md).

## Tarde: o Connect na máquina e os projetos em Cadastros

Depois do PR #18, o Bruno quis subir o Connect na máquina dele e puxar os projetos fictícios:

> "vamos subir o connect aqui na minha maquina também, e vamos testar a implementação, vamos puxar os projetos ficticios que estiverem lá"

O agente perguntou se os projetos deveriam aparecer já em Cadastros, antecipando a parte da fase 6 que lê a empresa do projeto:

> "Quero e eu quero testar o fluxo também, se eu criar um projeto no connect ele já traz instantaneamente para cá"

**O que o agente achou no código do Connect:** criar um projeto lá **não gera evento** para o Financeiro. O `project.changed` só sai quando um projeto que já existe muda, e o `project.created` vai só para o P+ Survey. Por isso o Financeiro busca a cada 30 s os projetos que mudaram (`GET /projects?updatedSince=`), e um projeto novo aparece em Cadastros em até ~30 s. O pedido ao Connect de um evento na criação está em [entregas-do-connect](../specs/entregas-do-connect.md).

**O que entrou:**
- a **Empresa no P+ Connect** no cadastro de cada empresa;
- o projeto do Connect com empresa ligada entra em Cadastros nessa empresa;
- só o que o Connect criou aqui é atualizado depois;
- o botão **Atualizar do Connect** voltou a Cadastros.

Os dados são fictícios, do `seed_all.py` do Connect. Um dump de produção do Connect foi descartado, porque tem dado pessoal real.

## 02/12: o projeto do Connect travado e completado no Financeiro

Vendo o projeto do Connect em Cadastros → Projetos, o Bruno pediu:

> "Precisamos colocar uma tag nos que já tinham antes e os que vierem do connect para diferenciar e coloca isso como filtro também na tela"

> "eu preciso também que não façamos nenhuma alteração nos projetos que vierem do Connect e não mude nada no Connect, eu quero que com o que tiver de campos cadastrados dos projetos eles venham para o financeiro, e eu quero que o término do cadastro do projeto seja feito no Financeiro"

**O que entrou:**
- **Etiquetas na lista:** **Do Connect** ou **Do Financeiro**, mais **Completar cadastro** no projeto do Connect que ainda está sem cliente, unidade ou centro de custo.
- **Filtro de origem:** Todas, Do Connect, Do Connect · completar cadastro e Do Financeiro (a opção do meio saiu na validação, abaixo).
- **Dados do Connect:** o projeto chega com tudo o que o Connect manda (número, nome, empresa, ROC, cliente do Connect, início, fim previsto, situação, prazo de pagamento, valor por entrevista e orçamento). Isso aparece na edição **só para ler**.
- **O que não se altera aqui:**
  - número e nome não se editam (o que vier na edição é ignorado), e a situação acompanha o Connect;
  - a unidade escolhida tem de ser da empresa com que o projeto veio;
  - o projeto do Connect não se exclui aqui.
- **O cadastro se completa no Financeiro:** cliente, unidade, centro de custo e observações. A coluna **Empresa** mostra a empresa do projeto mesmo sem unidade.
- **O Financeiro não escreve nada no Connect:** a conta de serviço só tem escopos de leitura.

### 02/12: validação com os dois sistemas na máquina

- **"Empresa que fatura" no Connect local:** o Bruno viu o campo na edição do projeto do Connect local e não no de produção. O campo é do próprio Connect (João, 30/11, na `develop`) e ainda não chegou à `main`, que é a versão de produção. É dele que vem a empresa com que o projeto entra em Cadastros. Decisão do Bruno: "Deixe como está então". O Connect não foi alterado.
- **Projeto criado no Connect durante o teste** (ROC 4124, "Projeto_Teste"): entrou no Financeiro como **PRJ-3** na Pesquise Mais quando o Bruno clicou em **Atualizar do Connect**. O Bruno não o achou na lista por dois motivos: o nome "DEMO_4124_Projeto_Teste" é montado só na tela do Connect (sigla do cliente + ROC + título), e a busca de Projetos não procura pelo ROC.
- **Filtro de origem:** o Bruno pediu:

  > "Remova essa origem Connect Completar cadastro"

  O filtro ficou com **Todas as origens**, **Do Connect** e **Do Financeiro**. A etiqueta **Completar cadastro** continua na linha do projeto.
- **Campo Origem passando da borda:** com o rótulo "Origem" ao lado, o campo passava da borda direita do quadro da lista (o botão de escolha não encolhia). Corrigido, e o E2E confere que o campo fica dentro do quadro.
- **Filtro no relatório do projeto:** o Bruno pediu:

  > "Também quero um filtro dos projetos vindos do Connect aqui"

  A lista de **Relatórios → Relatório do projeto** ganhou o mesmo filtro **Origem** de Cadastros.
- **Como a conta do projeto do Connect entra no Financeiro:** o Bruno perguntou. A resposta segue o spec [pagamentos-a-pagar](../specs/pagamentos-a-pagar.md) e o plano: o lançamento agrupado por projeto × data de pagamento, com um item por pessoa, ainda não nasce sozinho (só o seed de demonstração cria). É condição da virada, junto com a planilha com a chave completa ([próximos passos](../planning/proximos-passos.md)).
- **A conta bancária com o código:** o Bruno simulou a baixa de duas contas e não as achou na Conferência bancária, e pediu:

  > "Eu preciso que em todos os lugares apareçam as contas bancárias e os códigos delas juntos também, porque aqui por exemplo eu acabei de simular uma baixa em duas contas e elas não aparecem na conferência bancária"

  As duas baixas foram na **Banco Itaú** (código 1, Pesquise Mais), e a Conferência estava na **Banco Inter** (código 20, IHEA). Além disso, a aba **Conferência** parte do extrato importado: sem extrato, a baixa aparece em **Extrato × sistema**, como "baixa sem linha no extrato". A conta passou a aparecer como **código · nome** em todo lugar.
- **Favicon:** o Bruno pediu "Quero colocar o favicon no financeiro também já". A aba mostrava o ícone genérico do navegador. O Financeiro passou a usar o mesmo `favicon.ico` do P+ Connect (a marca P+), em `frontend/src/app/favicon.ico`. O arquivo foi copiado; o Connect não mudou.
- **Extrato real do Itaú:** o Bruno perguntou se podia carregar o extrato OFX de 31/10 a 30/11 da conta corrente do Itaú (código 1). Pode: a descrição de cada linha fica cifrada e o arquivo não é guardado (Q44 segue com a DPO). O arquivo ficou fora do repositório, e antes foi feito um backup do banco local. Entraram 5.178 linhas, de 03/11 a 30/11. Depois de importar, ele perguntou:

  > "Porque não está aparecendo aqui agora"

  A Conferência mostrava 0 linhas. A tela esperava as sugestões em lote para mostrar a lista, e elas eram buscadas uma linha por vez (passava de 4 minutos). A lista passou a aparecer sem esperar, e as sugestões passaram a ser lidas de uma vez, com as mesmas regras ([Ajuste de 02/12](../specs/bancos-e-conciliacao.md#ajustes)). As baixas simuladas de 02/12 continuam em **Extrato × sistema**, porque o extrato termina em 30/11.
- **Período na Conferência:** com o extrato na tela, o Bruno mandou o print dos campos De e Até e pediu:

  > "Eu preciso daquele filtro de dia, mês, semana igual temos no Contas a pagar e a receber"

  A Conferência ganhou a mesma barra: setas, data com calendário e Dia, Semana, Mês, Ano, Tudo e Período. Ela abre em Tudo, como antes, e as visões partem do último dia do extrato importado ([Ajuste de 02/12](../specs/bancos-e-conciliacao.md#ajustes)).
- **Extrato × sistema em dezembro:** com o print da aba (Saídas no extrato R$ 0,00, só as baixas de 02/12), o Bruno perguntou:

  > "E essa parte do extrato × sistema não deveria também ser do que temos do extrato que eu carreguei versus o que lançamos no sistema"

  A aba já compara o extrato com as baixas, mas abria no mês de hoje. Em novembro, com o extrato real: saídas de R$ 1.909.304,96 no extrato contra R$ 1.262.136,25 de baixas no sistema. As abas passaram a abrir no mês do último extrato.
- **Tabelas no padrão e ordenáveis:** com o print do Saldo do mês, o Bruno pediu:

  > "Essa tabela também do Saldo do mês não está legal a disposição dela na tela, tudo isso tem que ser padrão, tamanhos de fontes e disposição e também tamanho das tabelas, está vendo que a coluna de a conferir está muito à direita?"

  > "AS TABELAS TEM QUE SEMPRE TER COLUNAS ORDENADAS TAMBÉM" / "SEMPRE"

  As tabelas da Conferência passaram a ordenar pelas colunas (a lista do extrato, no servidor), e o Saldo do mês ficou com as colunas de valor da mesma largura. A regra entrou no padrão de interface e na revisão de interface, para valer em toda tabela nova, e no mesmo dia passou para todas as tabelas do sistema (Início, Divergências, Notas e RPA, relatórios, DRE, Incentivos, Acessos, Demandas, as janelas de Contas a pagar e a receber e os painéis de itens e de repetição).
- **Empresa que fatura saiu do Connect (04/12):** depois da conferência só de leitura contra o Connect de dev (6 projetos, nenhum com empresa), o Bruno avisou:

  > "O João removeu isso, então não vamos mais ter isso. Os projetos do Connect vão ter que vir para o Financeiro sem a empresa"

  O Connect tirou o `company` do projeto em 01/12 (PR #197 de lá: "a empresa que fatura é escolhida no cadastro de projetos do próprio Financeiro"). Perguntado como os projetos entram (no Connect de produção são cerca de 1.400), o Bruno escolheu **todos, sem empresa**: entram com a etiqueta "Completar cadastro", e a empresa sai da unidade que o financeiro escolher; número igual a um projeto daqui sem ligação não entra. Saíram a **Empresa no P+ Connect** de Cadastros → Empresas e a regra de unidade da mesma empresa ([ADR 0031, atualização de 04/12](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)).
