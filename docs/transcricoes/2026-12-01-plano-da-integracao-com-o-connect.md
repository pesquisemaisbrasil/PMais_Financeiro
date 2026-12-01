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
