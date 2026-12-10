# Spec: Documentos fiscais (NF, RPA e notas recebidas)

> **Módulo 3 — Contas a pagar e a receber**, com uma parte no **Módulo 1** (a NF do entrevistador sobe no Connect, mas não bloqueia o pagamento). Ordem e estado em [planning/roadmap](../planning/roadmap.md).

Contrato de como cada pagamento fica amarrado ao seu documento fiscal (nota fiscal, RPA, DANFE, cupom de reembolso ou "sem documento"), de como as notas são guardadas e de como a contabilidade recebe o que precisa.

## Comportamento

**Modelo fiscal do prestador** (entrevistador, recrutador, supervisor autônomo):
- No **cadastro do Connect**, a pessoa escolhe como recebe [Reunião 21/10 40:11–41:41]:
  - **NF** (pessoa jurídica): razão social, nome fantasia, CNPJ e o que mais o financeiro pedir (a fechar com a Camila: regime tributário? pendência N3);
  - **RPA** (autônomo, pessoa física): **CPF e PIS/NIT** bastam, além do nome e do endereço que o Connect já tem (decidido, D7). CPF inteiro depende do DPO (Q15). O cadastro avisa que há **desconto de 11% de INSS**.
- O cadastro deixa claro que a empresa trabalha só com esses dois modelos [Reunião 21/10 41:21–41:37].
- Isso mora no Connect, que é dono da pessoa. O Financeiro recebe só o modelo e o status do documento pela API (pendência N4).

**NF do entrevistador** (não bloqueia o pagamento, decisão do PO em 28/10/2026). Decidido ([decisões do PO após a reunião de 21/10](../transcricoes/2026-10-21-decisoes-pos-reuniao.md), D8):
- **O Connect guarda o arquivo**, agrupado **por projeto**, por **6 meses**. O papel financeiro baixa por projeto e leva para a **rede da empresa**, onde a nota fica 5 anos. Depois de 6 meses o Connect apaga.
- **O Financeiro não guarda o arquivo.** Recebe só o status ("recebida" ou "pendente") e confere número e valor na conciliação.
- A NF é enviada **no sistema**, pelo entrevistador ou pelo supervisor do projeto, e não mais por e-mail ao supervisor [Reunião 21/10 23:28, 34:35, 42:30].
- Ela fica ligada aos itens a pagar daquele pagamento (projeto + período).
- **Quem recebe por NF e não enviou a nota continua na planilha de pagamento.** A pessoa aparece com o aviso "NF pendente" e o valor; o aviso só serve para o financeiro cobrar a nota. Decisão do PO em 28/10/2026 (antes, a reunião de 21/10 exigia a nota para pagar [Reunião 21/10 42:30–42:44]).

**RPA:**
- O Financeiro gera a **lista de RPA** do período (pessoa, valor bruto, projeto) para a **contabilidade**, que emite os recibos e devolve [Reunião 21/10 39:44–40:11].
- O valor a pagar é o **líquido**, depois do desconto de INSS.
- O RPA devolvido é anexado ao item.

**Incentivo ao respondente:** não tem nota fiscal [Reunião 21/10 39:16]. O item fica "incentivo — sem documento".

**Tela própria "Notas e RPA"** [Kickoff 03/11, K10]: o que é fiscal fica numa tela separada do pagamento, que só acompanha os documentos:
- **NF pendente** (só aviso, para o financeiro cobrar);
- **lista de RPA** do período;
- **conferência das notas do portal** (prefeitura / Emissor Nacional).

Ninguém paga nessa tela: a baixa, a importação de planilha e os anexos de cada pagamento ficam no lançamento de [contas-a-pagar](contas-a-pagar.md) ("eu vou abrir as contas do dia e sei que os anexos de planilha, nota fiscal, vai estar tudo ali" [Kickoff 03/11 13:23], Bruna).

**Notas recebidas de fornecedores** (cerca de 300 por mês [Reunião 21/10 38:57–39:16]):

| Tipo | Exemplo | Como chega |
|---|---|---|
| NFS-e (serviço) | prestadores PJ, fornecedores de serviço | e-mail; consulta no site da prefeitura e no Emissor Nacional |
| NF-e / DANFE com XML (produto) | compras | e-mail com XML |
| NFC-e (cupom) | padaria, mercado, material de apoio (reembolsos) | a pessoa envia junto com o pedido de reembolso |

- Cada nota é anexada ao título com:
  - número, data de emissão, fornecedor/emitente, valor e data de pagamento;
  - status (válida, cancelada).
- **Nome padrão do arquivo**, como a Bruna já usa: `{data de pagamento} {número da NF} {fornecedor} {valor} {data de emissão}` [Reunião 21/10 15:18].
- **Conferência de notas recebidas:** tela que cruza as notas emitidas contra o CNPJ da empresa (prefeitura / Emissor Nacional) com as notas anexadas aos títulos. Mostra as que faltam e as **canceladas** [Reunião 21/10 35:18–36:41].
  - A **captura automática** depende de pesquisa (pendência N2). A primeira versão importa o arquivo exportado desses portais.

## Regras

1. Todo item pago tem um documento fiscal ou a marca explícita "sem documento" com o motivo (incentivo, adiantamento, reembolso sem cupom, outro).
2. **A NF não é obrigatória para pagar.** Item de prestador "NF" sem nota entra na planilha ou no lote com o aviso "NF pendente". Quando a nota chega, o status vira "recebida" e o número e a data de emissão são preenchidos antes de a conciliação do item ser concluída.
3. A **data de emissão** é guardada separada da data de pagamento: há notas emitidas num mês e pagas no seguinte, com crédito de imposto já usado [Reunião 21/10 15:18–15:57].
4. **Guarda fiscal de 5 anos** (auditoria fiscal [Reunião 21/10 15:02]):
   - **NF do entrevistador:** os 5 anos ficam na **rede da empresa**. O sistema guarda **6 meses, no Connect**, agrupada por projeto, e apaga sozinho depois (D8). O Financeiro não guarda o arquivo.
   - **Notas de fornecedores e demais notas dos títulos:** continuam no cofre cifrado de [handoff/06 §4](../handoff/06-seguranca-e-lgpd.md), com `retainUntil`; apagar antes do prazo é bloqueado. Se o prazo de 6 meses vale para elas também, é a pendência Q17.
5. Nota marcada **cancelada** na origem gera alerta no título pago com ela.
6. RPA:
   - o desconto de INSS é calculado, nunca digitado;
   - a alíquota fica em configuração (11% hoje), com vigência;
   - o teto do INSS e as outras retenções são confirmados com a contabilidade (N3).
7. O arquivo de NF de pessoa de campo é dado pessoal fiscal: no Connect, acesso só do financeiro e do admin, com cada download auditado.
8. A exportação para a contabilidade (planilha de conciliação do mês) leva, por pagamento: data, valor, tipo de documento, número da NF, data de emissão e emitente.

## Casos negados

| Situação | HTTP | `detail` |
|---|---|---|
| NF sem número ou data de emissão | 422 | Informe o número e a data de emissão da nota |
| Apagar nota antes do prazo de guarda | 409 | Essa nota precisa ser guardada até dd/mm/aaaa |
| Arquivo de nota fora dos tipos aceitos | 422 | Envie PDF ou XML da nota |
| Usuário sem permissão baixa a NF de um entrevistador | 403 | Seu perfil não permite essa ação |
| Registrar NF de quem não recebe por NF | 422 | Essa pessoa não recebe por NF |
| Registrar NF com emissão depois de hoje | 422 | A data de emissão não pode ser depois de hoje |
| Registrar NF num lançamento cancelado | 409 | Esse lançamento foi cancelado |
| Registrar NF de uma pessoa que não existe | 404 | Pessoa não encontrada |
| Lista de RPA com o mês fora do formato | 422 | Escolha o mês no formato AAAA-MM |

## Critérios de aceite

- [ ] Um entrevistador cadastrado como NF com R$ 600 a pagar e sem nota entra na planilha com o aviso "NF pendente". Depois de enviada, o aviso some.
- [x] Um entrevistador RPA com R$ 1.000 brutos aparece na lista de RPA e é pago pelo líquido (R$ 890 com 11%).
- [ ] Um lançamento agrupado de 10 pessoas mostra, por item: 5 NF, 2 RPA, 2 incentivos e 1 "NF pendente" (que também entra no pagamento).
- [ ] A conferência do mês lista uma NFS-e emitida contra o CNPJ que não está anexada a nenhum título.
- [ ] Uma nota cancelada na prefeitura gera alerta no título pago com ela.
- [ ] A exportação para a contabilidade traz número e data de emissão de cada NF.
- [ ] A tela "Notas e RPA" lista a NF pendente, a lista de RPA e a conferência de notas, e não tem ação de baixa nem de importar planilha; o link do item leva ao lançamento em Contas a pagar.
- [ ] A NF anexada a um item aparece no lançamento do contas a pagar, junto da planilha e dos comprovantes.

## Onde está no código

- Tela Notas e RPA (26/11): `backend/services/fiscal_documents.py`, `backend/api/fiscal_documents.py` (`GET /fiscal/pending-invoices`, `PUT /fiscal/items/{id}/invoice`, `GET /fiscal/rpa` e `/fiscal/rpa/export`), `backend/schemas/fiscal_documents.py`; tela `frontend/src/app/(app)/notas-e-rpa/page.tsx` e `frontend/src/lib/fiscal.ts`. O dia do pagamento de cada pessoa é `item_paid_on` em `backend/services/payable.py`. Testes: `backend/tests/test_notas_e_rpa.py`, `frontend/e2e/notas-e-rpa.spec.ts`.
- O INSS do RPA: percentual em `backend/services/tax_rates.py` (`inss`, fora das retenções da conta), aplicado na importação da folha em `backend/services/payable_import.py`.
- O cadastro do modelo fiscal e o envio da NF ficam no Connect (pendência N4). A conferência das notas do portal ainda não existe (PF-68).

Origem do requisito:

- [Reunião 21/10 14:12–22:55, 23:28–25:50, 34:35–42:44].
- [handoff/01 "Fora do escopo"]: NF/RPA estava fora; a reunião de 21/10 trouxe para dentro.

## Ajustes

- 2026-10-21: spec criado a partir da reunião de 21/10.
- 2026-10-21: NF do entrevistador passa a ficar 6 meses no Connect, por projeto, e 5 anos na rede da empresa; o Financeiro só recebe o status. Dados do RPA: CPF e PIS/NIT. [decisões do PO após a reunião de 21/10](../transcricoes/2026-10-21-decisoes-pos-reuniao.md).
- 2026-10-28: **a NF do entrevistador/prestador continua subindo no Connect, mas não é mais obrigatória para pagar.** "NF pendente" é só aviso, e quem está com NF pendente entra na planilha e no pagamento. Muda a regra 2 e o comportamento acima, e some o caso negado 409 "pessoas recebem por NF e ainda não enviaram a nota". Decisão do PO em 28/10/2026 (nota na D8 das [decisões de 21/10](../transcricoes/2026-10-21-decisoes-pos-reuniao.md)).
- 2026-11-03: **notas e RPA ficam numa tela própria ("Notas e RPA")**, só para acompanhar o que é fiscal; o pagamento, a importação de planilha e os anexos de cada pagamento ficam em Contas a pagar ([kickoff](../transcricoes/2026-11-03-kickoff-com-o-financeiro.md), K10, B7).
- 2026-11-26 (**tela Notas e RPA**, PF-66 e PF-67; decisões do Bruno no [registro de 26/11](../transcricoes/2026-11-26-notas-e-rpa.md)). Fica em Financeiro → Notas e RPA, bloqueável por pessoa (`notas-e-rpa`). Não tem baixa nem importação: o link de cada linha leva ao lançamento em Contas a pagar.
  - **NF pendente:**
    - **Quem aparece:** quem recebe por NF e ainda não tem a nota (status diferente de "Recebida", que vale mesmo sem o número, como vem da planilha ou do Connect), nos lançamentos que valem (sem excluídos, cancelados e substituídos), do vencimento mais antigo ao mais novo.
    - **Colunas:** pessoa, projeto, lançamento, vencimento, situação e valor. Os filtros são projeto e busca (pessoa ou lançamento).
    - **Registrar NF:** pede o número e a data de emissão (as duas obrigatórias; a emissão não pode ser depois de hoje). A pessoa passa a "NF recebida" e sai da lista, e o registro fica no histórico do lançamento, com o nome da pessoa.
    - **O Connect:** quando ele mandar o status da NF (N4), preenche os mesmos campos.
  - **RPA do mês:**
    - **Quem aparece:** quem recebe por RPA e **foi paga no mês** escolhido. O dia vale o do comprovante da pessoa ou, se não houver, o da última baixa quando o lançamento inteiro está pago. Com baixa parcial, sem comprovante, a pessoa não entra, porque não dá para saber quem recebeu.
    - **Colunas:** bruto, INSS e líquido, com o total. Exportar Excel leva a mesma lista para a contabilidade. O filtro é a empresa.
    - **O INSS:** é o bruto menos o líquido guardados na importação, nunca digitado. Lançamento antigo sem o bruto guardado mostra o líquido como bruto e o INSS zerado.
  - **INSS configurável:** o percentual do INSS do RPA vai para Cadastros → Impostos retidos (11% hoje) e vale para as folhas importadas daqui para frente; o já importado não muda. Ele não entra nas retenções das contas a pagar. O teto do INSS continua de fora (N3).
  - **Fora desta entrega:**
    - a conferência das notas do portal (PF-68), que espera um arquivo exportado do portal;
    - o CPF e o PIS na lista de RPA, que dependem da Q15 com o DPO. A contabilidade completa esses dados no recibo.
  - **Layout como no protótipo** (pedido do Bruno, 26/11): uma tela só, sem abas.
    - **No alto,** três números: NF pendente, RPA no mês (com o INSS) e Notas do portal, este em breve.
    - **Lado a lado,** a Lista de RPA, com as setas do mês e Exportar, e a NF pendente, com Registrar NF em cada pessoa.
    - **Embaixo,** a Conferência de notas recebidas, ainda "em breve".
    - **Embaixo do nome de cada pessoa,** o lançamento (com link), o projeto e o valor ou o dia do pagamento. O projeto não se repete quando a descrição do lançamento já o traz.
- 2026-12-10: sai da tela o que ainda não funciona (pedido do Bruno: nada de "em breve" em tela pronta).
  - **No alto,** dois números: NF pendente e RPA no mês. O número Notas do portal sai.
  - **Embaixo,** sai a Conferência de notas recebidas. Ela volta quando a PF-68 tiver o arquivo exportado do portal.
