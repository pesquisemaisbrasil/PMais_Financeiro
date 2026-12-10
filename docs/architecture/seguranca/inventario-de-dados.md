# Inventário de dados do login

O que o Financeiro guarda para a pessoa entrar e manter a sessão. Os dados de Contas a pagar e dos cadastros estão na [tabela do README](README.md). Tratamento correspondente: [ROPA](lgpd/ropa.md). Prazos: **propostos**, a validar com o DPO ([Q26](../../planning/perguntas-abertas.md)).

| Dado | Tabela e coluna | Como fica guardado | Por quê | Prazo proposto |
|---|---|---|---|---|
| Nome | `users.name` | Em claro | Mostrar quem está logado e quem fez cada ação | Enquanto a conta existir |
| E-mail | `users.email` | Em claro, em minúsculas | Identificar a conta e entrar | Enquanto a conta existir |
| Senha | `users.passwordHash` | Só o hash da senha. Desde 06/12, a senha redefinida em Acessos vai para `record_events` (`userPassword`: quem redefiniu e o nome da pessoa, nunca a senha) | Primeiro fator do login por senha | Enquanto a conta existir |
| Papel e situação | `users.role`, `users.status` | Em claro. Desde 07/12, o cadastro e a troca de nível pela tela vão para `record_events` (`userCreated`, `userRole`: quem fez, o nome da pessoa e o nível de antes e de depois). Desde 10/12, remover pela tela desativa a conta (`status = inactive`, sem apagar) e vai para `record_events` (`userRemoved`: quem removeu e o nome da pessoa) | Dizer o que a pessoa pode fazer e barrar conta desativada | Enquanto a conta existir |
| Troca da senha inicial | `users.mustChangePassword` | Sim ou não. A senha inicial só existe como o hash em `passwordHash`, que a senha nova substitui | Pedir a senha nova da pessoa no primeiro acesso, antes do autenticador (25/11) | Enquanto a conta existir |
| Chave do autenticador (TOTP) | `users.totpSecretEncrypted` | Cifrada (AES-256-GCM), nunca em claro | Segundo fator | Enquanto o MFA estiver ativo |
| Controle do TOTP | `users.totpLastUsedStep`, `mfaFailedAttempts`, `mfaLockedUntil`, `mfaEnabledAt` | Números e datas | Impedir código repetido e adivinhação | Enquanto a conta existir |
| Códigos de recuperação | `mfa_recovery_codes.codeHash`, `usedAt` | Só o hash; o código aparece uma vez | Entrar se o autenticador for perdido | Até o uso, ou até o MFA ser refeito |
| Pedido de senha nova (06/12/2026) | `notifications` dos admins | Nome e e-mail de quem pediu, no aviso | Os admins saberem quem pediu e redefinirem a senha em Acessos | A definir com o DPO (Q26) |
| Tentativas de login | `login_events` | HMAC do e-mail digitado (não o e-mail), IP **mascarado**, user-agent, motivo, data. Nunca a senha | Limitar tentativas e auditar acessos | **6 meses** (mínimo do Marco Civil, art. 15) |
| Navegadores liberados (ADR 0022) | `trusted_browsers` | Hash do cookie do navegador (nunca o valor), nome do navegador ("Chrome no Windows"), IP **mascarado**, situação, datas do pedido, da decisão e do último uso, e quem decidiu. Nada é apagado (sem `DELETE` para a role da app) | Só abrir o sistema nos computadores que um admin liberou, e mostrar ao admin o que ele está liberando | A definir com o DPO (Q57) |
| Identificador da pessoa no Google ou na Microsoft | `sso_identities.provider`, `subject` | Em claro (Google: `sub`; Microsoft: `tid:oid`). Não é e-mail nem documento | Achar a conta mesmo se o e-mail mudar ou for reaproveitado | Some junto com a conta |
| Sessões | `refresh_tokens` | Hash do token, família, validade, se veio do SSO | Manter a pessoa logada e derrubar sessão roubada | **30 dias depois de expirar ou ser revogada** |
| Último acesso | `users.lastSignedInAt` | Data | Mostrar na administração | Enquanto a conta existir |

## O que o login não guarda

- **CPF.** Nunca ([ADR 0004](../adr/0004-cpf-de-usuario-fora-do-financeiro.md)).
- **A senha, o e-mail digitado nas tentativas e o IP completo.**
- **O código TOTP e a chave do autenticador em claro.**
- **Dados da conta Google ou Microsoft** além do identificador fixo acima. O e-mail do provedor só é usado no momento do login e não é copiado.

## Hoje o banco só cresce

Hoje nada apaga `login_events` nem `refresh_tokens`. A rotina de limpeza **já existe e está desligada**: `backend/scripts/purge_login_data.py`, sobre `services/retention.py`. Sem prazo configurado ela não faz nada; com prazo, **só conta** o que apagaria, e apaga apenas com `--apply`. Tentativa de login passa do prazo contado da data em que aconteceu; sessão, da data em que **expirou** (sessão revogada só entra depois de expirar). Os prazos entram em `LOGIN_EVENTS_RETENTION_DAYS` e `REFRESH_TOKENS_RETENTION_DAYS` quando o DPO decidir (Q26). Enquanto isso, o crescimento é pequeno (duas pessoas usando todo dia).

## Comprovantes Pix (PF-56)

| Dado | Tabela e coluna | Como fica guardado | Por quê | Prazo |
|---|---|---|---|---|
| Nome do recebedor lido no comprovante | `payment_receipts.payeeNameEncrypted` | Cifrado (AES-256-GCM). Aparece na tela só quando a chave não casa com ninguém | Descobrir de quem é um Pix de chave desconhecida | A definir com o DPO (Q5, Q19) |
| Chave Pix do recebedor | `payment_receipts.payeeKeyHash`, `payeeKeyMasked` | Só o hash (HMAC) e a máscara (`mar***@exemplo.com`). A chave inteira nunca é gravada | Casar comprovante com a pessoa e mostrar sem expor | A definir com o DPO |
| Valor, data e ID da transação (`e2eId`) | `payment_receipts.amount`, `paidOn`, `e2eId` | Em claro | Conciliar a baixa e impedir pagar o mesmo Pix duas vezes | A definir com o DPO |
| Projeto do Connect (02/12, ADR 0031): o que o Connect manda do projeto, só para mostrar, com o **cliente do projeto (código e nome)** | `project_refs.code`, `roc`, `status`, `clientCode`, `clientName`, `startDate`, `finishDate`, `valuePerInterview`, `budget` | Em claro. O cliente é a empresa contratante; de cliente pessoa física ou MEI, o nome é dado pessoal. Vai a quem abre Cadastros (como a lista de clientes) | Mostrar no projeto o que veio do Connect, sem copiar o cadastro de cliente de lá | Enquanto o projeto existir no Connect; a definir com o DPO (Q5) |
| Quem recebeu (id da pessoa no Connect) | `payment_receipts.connect_interviewer_id`, `connect_payable_items.connect_interviewer_id` | Número, sem nome | Ligar a baixa à pessoa sem copiar o cadastro dela | A definir com o DPO |
| Adiantamento da pessoa no projeto (03/12, fase 1) | `connect_payable_items` com `kind = adiantamento`: `connect_advance_id`, valor, dia do lançamento, vencimento, situação e dia do pagamento | Número e valores, sem nome nem chave. O saldo por pessoa (`/balances`) só aparece na tela e não é gravado | Pagar o adiantamento na mesma baixa das entrevistas (Q63) | A definir com o DPO |
| Aprovação na Conferência do Connect (08/12) | `connect_payable_items.approved_amount`, `approved_due`, `approved_at`, `approved_by_id` | Valor e vencimento aprovados de cada item, quando e o **id de quem aprovou** (usuário do Financeiro); sem nome do entrevistador. Os **nomes das pessoas e da equipe do projeto** (coordenação e supervisão, com quem é a responsável) que a tela mostra são lidos do Connect na hora, ficam só em memória e **não são gravados** nem vão para o log. O histórico da conta (`payable_events`) guarda só o número de entrevistadores e o valor aprovado | Só o lançamento aprovado vira conta a pagar, com a prova de quem aprovou e quando | O do item do espelho; a definir com o DPO (Q5) |
| Aviso de evento do Connect (03/12, fase 2) | `inbound_events`: `eventId`, `seq`, tipo, versão, quando aconteceu, o projeto do Connect ou o `paymentRef` a reler, origem (webhook ou feed) e quando foi tratado; desde 04/12 (fase 3), só no `interviewer.pix_changed`, o **id da pessoa no Connect** (`connect_interviewer_id`); `connect_feed_cursor`: até onde o feed foi lido | Em claro. O id é o do Connect, sem nome nem chave; o resto do aviso é descartado | Reler no Connect só o que mudou, não tratar o mesmo aviso duas vezes e achar as contas da pessoa que trocou a chave | Apagado 35 dias depois de tratado |
| Registro das chamadas ao Connect (07/12, fase 5) | `integration_call_logs`: direção (saída ou entrada), método, rota no modelo sem ids (`/payments/{id}`), resposta HTTP ou tipo da falha, duração, `requestId` (na saída, o `X-Request-Id`; na entrada, o `eventId`) e tentativa | Sem dado pessoal: corpo, parâmetros, token e cabeçalhos nunca entram, e todo trecho do caminho fora da lista conhecida vira `{id}` | Acompanhar a integração na virada e depois dela (`make chamadas-connect`) e achar a mesma chamada no log do Connect | As leituras que deram certo saem em 7 dias; o resto, em 90 dias |
| Planilha baixada e planilha desatualizada (04/12, fase 3) | `payables.sheetGeneratedAt`, `payables.sheetStaleAt` | Só datas, sem dado pessoal | Avisar, antes de outra planilha, que uma já foi baixada, e que a baixada ficou velha (chave trocada, valor ou pessoas mudados) | O da conta |
| Diferença da conferência diária (03/12, fase 2) | `connect_reconciliation_diffs`: projeto, dias em que foi vista, mensagem com contagem e soma por situação; na resolução, quem marcou, quando e o que foi feito (texto livre que recusa CPF e chave Pix) | Números, sem nome nem chave | Mostrar em Divergências quando o espelho e o Connect não batem | A definir com o DPO |

| Dia em que a pessoa foi paga no lançamento | `payable_items.paidOn`, `connect_interviewer_id` | Data e número, sem nome nem chave | Mostrar quem já foi paga em cada lançamento | A definir com o DPO |
| Divergência resolvida: quem marcou, quando e **o que foi feito** (texto livre) | `payment_requests.resolvedAt`, `resolved_by_id`, `resolutionNote` | Em claro. O servidor recusa texto com CPF ou com cara de chave Pix (e-mail, telefone, chave aleatória) | Saber o que se fez com a baixa recusada | A definir com o DPO |
| Baixa desfeita pelo Connect (07/12, fase 4): o motivo, **a observação** (texto livre), o dia, quem pediu e o estado do pedido | `payment_reversals` (`reason`, `note`, `reversedOn`, `requested_by_id`, `status`, `lastError`, datas); `receipt_allocations.reversedAt` | Em claro. A observação é texto livre (pode ter o nome de alguém) e vai também ao P+ Connect; o servidor recusa texto com CPF, CNPJ, e-mail, telefone ou chave aleatória | Desfazer no Connect e aqui a baixa do Pix devolvido ou casado errado, com a prova de quem pediu e por quê | A definir com o DPO (Q5) |

**O que o comprovante não guarda:** o PDF (lido em memória e descartado), o CPF do recebedor, agência e conta, o bloco do pagador, o código de autenticação e o texto bruto. Nada disso vai para log.

## Cadastro de cliente e fornecedor (contas a pagar e a receber)

| Dado | Tabela e coluna | Como fica guardado | Por quê | Prazo |
|---|---|---|---|---|
| CNPJ do cliente ou fornecedor | `customers.document`, `suppliers.document` | Só os 14 dígitos, em claro. CPF nunca é guardado | Identificar a empresa e impedir cadastro repetido | Enquanto o cadastro existir |
| Contato (nome, telefone e e-mail) | `customers.contactName`, `phone`, `email` (e o mesmo em `suppliers`) | Em claro | Falar com a empresa sobre cobrança e pagamento | A definir com o DPO (Q5) |
| Ficha do cliente: IE (inscrição estadual), segundo e terceiro telefone, e-mail alternativo e observações | `customers.stateRegistration`, `phone2`, `phone3`, `emailAlt`, `notes` | Em claro. RG e CPF nunca: a IE e as observações que parecem CPF são recusadas | Falar com a empresa e emitir nota com a IE certa | A definir com o DPO (Q5) |
| Endereço do cliente (opcional): país, CEP, rua, número, complemento, bairro, cidade e UF | `customers.addressCountry`, `addressZip`, `addressStreet`, `addressNumber`, `addressComplement`, `addressDistrict`, `addressCity`, `addressState` | Em claro. De cliente pessoa física ou MEI é dado pessoal | Enviar cobrança e nota; saber onde a empresa fica | A definir com o DPO (Q5) |
| Cadastro igual ao do sistema antigo (24/11): **código no sistema antigo** (cliente, fornecedor, empresa, unidade e centro de custo), **origem** do cliente e do fornecedor, a **ficha do fornecedor igual à do cliente** (IE, telefones 2 e 3, e-mail alternativo, observações e endereço; de fornecedor pessoa física é dado pessoal), **IE** da empresa e da unidade, **apelido** e **CNPJ** da unidade | `customers.legacyCode`, `origin`; `suppliers.legacyCode`, `origin`, `stateRegistration`, `phone2`, `phone3`, `emailAlt`, `notes`, `addressCountry`, `addressZip`, `addressStreet`, `addressNumber`, `addressComplement`, `addressDistrict`, `addressCity`, `addressState`; `companies.legacyCode`, `stateRegistration`; `business_units.legacyCode`, `nickname`, `document`, `stateRegistration`; `cost_centers.legacyCode`; `bank_accounts.legacyCode`, `impactsCashFlow` | Em claro. Vêm da tela ou do .csv do sistema antigo (`backend/scripts/importar_cadastros.py`), que é lido em memória e não fica guardado. Na importação, o CPF nunca entra: o documento de pessoa física (ou com 11 dígitos) e o CNPJ inválido ficam de fora, e o CPF que aparece nas observações é trocado por "(CPF retirado)"; a observação de fornecedor que fala de Pix, banco, agência ou conta não é guardada (Q23); a prévia no terminal mostra o código do cliente, nunca o nome | Ter o cadastro igual ao do sistema antigo durante a migração | Enquanto o cadastro existir |
| Quem recebeu e quanto (título a receber) | `receivables`, `receivable_payments` | Cliente por id, valores, datas e conta bancária; sem dado pessoal além do contato acima | Controlar o que a empresa tem a receber | A definir com o DPO (Q5) |
| Projeto e o padrão do lançamento (testes de 16/11) | `projects.code`, `title`, `customer_id`, `unit_id`, `cost_center_id` | Em claro. Só ids de cadastros: nenhum dado pessoal novo (o cliente pessoa física já está no cadastro de clientes) | Preencher a unidade e o centro de custo do lançamento ([ADR 0021](../adr/0021-projeto-cadastrado-no-financeiro-provisorio.md)) | Enquanto o projeto existir |

## Documentos anexados às contas a pagar, aos títulos a receber e aos clientes

| Dado | Tabela e coluna | Como fica guardado | Por quê | Prazo |
|---|---|---|---|---|
| O arquivo (nota, boleto, contrato, comprovante) | Bucket `financeiro-arquivos`, objeto `payable/{id}/{código}.bin` | **Cifrado** (AES-256-GCM, chave própria por arquivo, embrulhada pela `FILES_MASTER_KEY`). Nunca em claro, nunca no banco | Guardar o documento onde a equipe o procura | A definir com o DPO (Q5, F6). Hoje nada apaga |
| Nome, tipo, tamanho e SHA-256 do arquivo | `payable_attachments.name`, `contentType`, `size`, `fileSha256`, `fileKey` | Em claro. O nome do arquivo pode trazer nome de pessoa | Listar e conferir que ninguém mexeu no arquivo | Mesmo do arquivo |
| Quem anexou, quando; quem tirou, quando e por quê | `payable_attachments.uploaded_by_user_id`, `createdAt`, `deletedAt`, `deleted_by_user_id`, `deletedReason`; `payable_events` | Em claro | Auditoria: cada inclusão, download e remoção fica no histórico da conta | Mesmo do arquivo |
| Documento do cliente (contrato, ficha): o arquivo, o nome, o tipo e quem anexou, baixou, renomeou e tirou | Bucket `financeiro-arquivos`, objeto `customer/{id}/{código}.bin`; `customer_attachments`; trilha em `record_events` | Cifrado, como os das contas; remover é lógico (o arquivo fica no cofre) | Guardar o contrato e os papéis do cliente | A definir com o DPO (Q5) |

**O conteúdo do arquivo pode ter dado pessoal** (nota de pessoa física, RPA, contrato). O sistema **não lê** o arquivo: não extrai nem copia nada dele. O arquivo só sai pela API, com download auditado, sem URL pública. Se uma nota trouxer CPF, ele está dentro do arquivo cifrado; o banco continua sem campo de CPF. Tirar um documento da conta é lógico: o arquivo continua guardado.

## Planilha de incentivos e de folha de campo

| Dado | Tabela e coluna | Como fica guardado | Por quê | Prazo |
|---|---|---|---|---|
| Nome da pessoa e valor a pagar | `payable_items.name`, `amount` | Em claro | Saber quem recebe cada valor do lançamento | A definir com o DPO (Q5) |
| Data da pesquisa de cada respondente | `payable_items` | Em claro, ligada ao nome | Calcular a data de pagamento e devolver o cronograma ao projeto | A definir com o DPO (Q5) |
| Chave Pix **mascarada** | `payable_items.pix_masked` | 3 primeiros e 2 últimos caracteres, como o Connect mostra. **A chave completa nunca é guardada**, nem vai para a prévia ou para o log. **Numa chave que é CPF ficam 5 dos 11 dígitos (os 2 de controle entre eles)**: decisão provisória do Bruno (12/11/2026), a confirmar com o DPO (Q22) | Mostrar, na tela Incentivos, qual chave cada pessoa tem, sem expor a chave | A definir com o DPO (Q5 e Q22) |
| Número e data da NF, valor bruto do RPA (folha de campo) | `payable_items` | Em claro | Acompanhar o documento fiscal e o desconto de INSS | A definir com o DPO (Q5) |
| Chave Pix **completa** da planilha de pagamento da conta Do Connect (04/12/2026) | **Não é guardada** | Pedida ao Connect na hora (`payment-sheet/with-pix`), só em memória até o arquivo .xlsx sair para quem baixou; a planilha não é anexada. O histórico da conta (`payable_events`) guarda só quem gerou, quando e quantas chaves vieram | Pagar por Pix a pessoa certa | Nenhum (não fica) |
| **Folha do Connect** (03/12/2026): nome de exibição do entrevistador, id dele no Connect, valor a pagar, tipo do documento (NF, RPA ou Sem NF) e situação da NF (Recebida ou Pendente) | `payable_items.name`, `connect_interviewer_id`, `amount`, `documentType`, `invoiceStatus` | Em claro. **Copiados do P+ Connect** pela API de integração (só leitura) e atualizados a cada rodada da busca; sem chave Pix, sem CPF. Nunca vão para o log (só contagens) | Mostrar quem recebe cada valor do lançamento "Do Connect" em Contas a pagar | A definir com o DPO (Q5) |

O arquivo da planilha **não é guardado**: é lido na hora e descartado.

No **Carregar incentivos** (18/11/2026), os títulos da planilha atual do financeiro também são reconhecidos, sem guardar nada novo: o nome vem de `Beneficiário` ou `Nome Completo`, e o `STATUS` só é lido para deixar de fora quem já recebeu. `PEDIDO EM`, `COMPROVANTES SALVOS NA REDE` e `OBS` não são lidas. A **planilha modelo** não traz dado pessoal: só os títulos das colunas, um exemplo fictício, o código e o nome dos projetos abertos, as contas do plano de contas e as formas de pagamento.

## Relatório do sistema antigo (migração das contas a pagar)

| Dado | Tabela e coluna | Como fica guardado | Por quê | Prazo |
|---|---|---|---|---|
| Nome do fornecedor **sem cadastro** (texto do relatório) | `payables.payeeName` | Em claro. Fornecedor que já existe nos cadastros não passa por aqui (a conta liga ao cadastro) | Saber a quem pagar até o fornecedor ser cadastrado | A definir com o DPO (Q5) |
| Descrição e número do documento de cada conta | `payables.description`, `documentNumber` | Em claro. O sistema antigo põe a chave Pix na descrição ("PIX CPF ..."): **CPF** em qualquer coluna de texto é **retirado** antes de gravar (fica "(CPF retirado)"), a prévia avisa, e ele nunca é guardado nem entra na chave da linha | Reconhecer a conta que veio do sistema antigo | A definir com o DPO (Q5) |
| **Linha digitável do boleto** (de banco ou de concessionária) que o relatório traz na descrição | `payables.barcode` | Em claro. É o código do boleto a pagar, sem dado de pessoa; sai da descrição antes de se procurar CPF | Pagar o boleto sem digitar de novo | A definir com o DPO (Q5) |
| Valores, datas e a **baixa** das linhas pagas (data, valor, conta bancária da empresa e a observação "Importada do relatório do sistema antigo") | `payables`, `payable_payments` | Em claro, como qualquer conta e baixa | Ter o histórico pago e o saldo a pagar certos | A definir com o DPO (Q5) |
| **Chave da linha** do relatório | `payables.importKey` | **HMAC** (SHA-256 com a chave permanente de hash). Não permite recuperar fornecedor, valor nem descrição | Reenviar o relatório, ou um mais novo, só cria o que ainda não existe | Enquanto a conta existir |

O arquivo do relatório **não é guardado**: é lido na hora e descartado. O resumo dele (`payables.importHash`) só serve para saber de que arquivo veio cada conta.

## Solicitações da equipe (versão de demonstração)

O botão **Enviar solicitação** da demonstração é a única coisa dela que sai do navegador ([spec](../../specs/solicitacoes.md), [ADR 0019](../adr/0019-solicitacoes-da-demonstracao-no-netlify.md)). Fica **fora da empresa**, no Netlify (operador, servidores fora do Brasil).

| Dado | Onde | Como fica guardado | Por quê | Prazo |
|---|---|---|---|---|
| Tipo (bug, regra ou melhoria), **descrição**, tela de origem, **nome de quem estava logado** (hoje a conta fictícia "Bruna Demonstração"), data e hora | Netlify Blobs do site da demonstração, store `solicitacoes`, chave `solicitacao/<id>` | Em claro. A descrição é texto livre: pode citar pessoas, por isso a regra é usar só dados de exemplo | Corrigir e melhorar o sistema a partir do teste da equipe | A definir com o DPO (Q50). Nada apaga hoje; apagar é pelo painel do Netlify |
| **Imagem** (print da tela) | Mesmo store, chave `imagem/<id>` | Em claro; só PNG, JPG, WEBP ou GIF (conferido pelos bytes), até 4 MB | Mostrar o problema | A definir com o DPO (Q50) |
| Chave do desenvolvimento | Variável `SOLICITACOES_CHAVE` do site no Netlify; no navegador de quem entra no acesso Desenvolvimento (`localStorage`) | Em claro nas duas pontas | Ler a lista e as imagens | Enquanto valer; trocar a chave no Netlify invalida a do navegador |

## Demandas e telas bloqueadas (19/11/2026)

O **Abrir demanda** do sistema de verdade guarda no servidor da empresa ([spec](../../specs/demandas.md), [ADR 0023](../adr/0023-tres-niveis-de-acesso-e-telas-por-pessoa.md)). Só o super admin lê.

| Dado | Tabela e coluna | Como fica guardado | Por quê | Prazo |
|---|---|---|---|---|
| Tipo, **descrição** (texto livre), tela de origem, quem abriu (`user_id`), data e hora | `demands` | Em claro no banco. A descrição pode citar pessoas | Corrigir e mudar o sistema a partir do pedido da equipe | A definir com o DPO (Q56). Nada apaga hoje |
| **Anexo** (print da tela ou PDF): pode mostrar dado real da tela, como nomes, valores e chaves Pix mascaradas | Cofre (`demand/<id>/...`); nome, tipo, tamanho e SHA-256 em `demands` | **Cifrado** (AES-256-GCM, chave amarrada à demanda), só PNG, JPG, WEBP ou PDF conferidos pelos bytes, até 10 MB | Mostrar o problema | A definir com o DPO (Q56) |
| Quando a demanda foi concluída e quem concluiu (o super admin), e o aviso no sino para quem abriu: tipo, data de abertura e nome de quem concluiu, sem a descrição | `demands.doneAt`, `demands.done_by_user_id`; `notifications` | Em claro no banco | Avisar quem abriu que o pedido foi atendido | A definir com o DPO (Q56) |
| Telas bloqueadas de cada pessoa | `users.blockedScreens` | Em claro; a troca vai para `record_events` (quem trocou, quando, quais telas) | Restringir o que cada pessoa vê | Enquanto a conta existir |
| Passeios já vistos por cada pessoa (09/12): só o nome do passeio (`geral` ou o endereço da tela); `*` é todos | `users.toursSeen` | Em claro, sem data nem histórico | O passeio abrir sozinho só para quem é novo, uma vez em qualquer computador | Enquanto a conta existir |

## Conferência bancária (PF-69 a PF-72)

| Dado | Tabela e coluna | Como fica guardado | Por quê | Prazo |
|---|---|---|---|---|
| Dados da conta bancária **da empresa**: banco, agência, número da conta, tipo, saldo inicial e a data dele | `bank_accounts` | Em claro. É dado da empresa, não de uma pessoa (no caso de empresário individual, pode identificar o titular) | Conferir o extrato e calcular o saldo do mês | Enquanto a conta existir |
| Linha do extrato: data, valor, ID da transação no banco | `bank_transactions.postedOn`, `amount`, `externalId` | Em claro. A linha é imutável (o banco de dados barra alterar e apagar) | Conferir o que o banco movimentou contra o que foi pago e recebido | A definir com o DPO (Q44) |
| Descrição da linha (o Pix traz o nome de quem pagou ou recebeu) | `bank_transactions.description_enc` | **Cifrada** (AES-256-GCM, amarrada à conta e à linha). Nunca vai para log, histórico ou evento | Achar a linha certa na conciliação | A definir com o DPO (Q44) |
| Chave de repetição da linha | `bank_transactions.dedupeKey` | **HMAC** com a chave permanente de hash da aplicação (`PIX_SECRET_KEY`), não SHA puro: sem o segredo, quem lê o banco não confirma "quem recebeu" calculando o hash de uma descrição conhecida | Reimportar o mesmo extrato sem duplicar linha | Junto com a linha |
| De cada importação: nome do arquivo, SHA-256, formato, período, quantas linhas entraram e quantas já estavam, quem importou e quando | `bank_statements` | Em claro. **O arquivo em si não é guardado** | Provar o que foi importado e avisar o mesmo arquivo de novo | A definir com o DPO (Q44) |
| Conciliação: a que lançamento (e pessoa) a linha foi ligada, a classificação, o número e a data de emissão da NF, o **motivo** da exceção (texto livre), quem conciliou e quando | `bank_reconciliations` | Em claro. O texto livre não deve trazer dado pessoal | Provar a origem de cada movimento e preparar a planilha da contabilidade | A definir com o DPO (Q44) |
| Histórico da conciliação (quem desfez, quando e por quê) | `bank_reconciliation_events` | Em claro. O texto da linha do extrato **nunca** entra aqui | Auditoria | Só recebe linhas novas; nada apaga hoje |
| Fechamento do mês: empresa, mês, quem fechou e quando; quem reabriu e o motivo; quem baixou a planilha da contabilidade | `period_closings`, `period_closing_events` | Em claro | Impedir mudança depois do fechamento e deixar rastro | A definir com o DPO (Q44) |

A **planilha da contabilidade** é montada na hora e **não é guardada**: traz a descrição do extrato (com nome de pessoa), a classificação, a NF e o lançamento. Cada download fica registrado no histórico do fechamento.

