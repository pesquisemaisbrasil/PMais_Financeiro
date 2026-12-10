# Spec: Acesso e auditoria

Contrato de login, sessão, MFA, papéis, permissões finas e trilha de auditoria do Financeiro. Os detalhes técnicos estão em [handoff/06](../handoff/06-seguranca-e-lgpd.md); este spec diz o que precisa acontecer e como verificar.

## Comportamento

- **Login** por **e-mail + senha** (`POST /auth/token`). O usuário interno não precisa de CPF, e o Financeiro não guarda CPF de ninguém.
- **SSO Google ou Microsoft** como alternativa à senha. Quem entra assim confirma no próprio provedor e não passa pela etapa de código do Financeiro. Por isso, a verificação em duas etapas precisa estar exigida nas contas da empresa, pelo administrador do Google e da Microsoft.
  - `GET /auth/sso/{google|microsoft}/start` leva ao provedor, e `GET /auth/sso/{google|microsoft}/callback` confere a volta e abre a sessão;
  - só entra quem já tem conta ativa no Financeiro: o SSO nunca cria conta;
  - a conta é achada pelo **identificador fixo** da pessoa no provedor (`sub` no Google; `tid` + `oid` na Microsoft), guardado em `sso_identities` no primeiro login. O e-mail só liga a conta nesse primeiro login: depois, e-mail trocado no provedor não muda a conta, e outra pessoa com o e-mail antigo não entra;
  - a Microsoft fica limitada à empresa (`MICROSOFT_TENANT_ID`), e o Google exige e-mail verificado;
  - sem as chaves do provedor, o botão continua na tela e avisa que ainda não está disponível.
- **Não há cadastro público:** quem cadastra é o super admin, em Acessos (abaixo). No servidor, `backend/scripts/create_user.py` (`make conta`, só Usuário ou Admin) continua; o primeiro super admin nasce com `make conta` seguido de `make definir-nivel`.
- **Cadastrar pessoas e definir o nível** (07/12/2026, pedido do Bruno: "só super admins podem cadastrar novos usuários"): em **Acessos → Pessoas e telas**, só o super admin vê **Cadastrar pessoa** e o botão **Nível** de cada linha.
  - O cadastro pede nome, e-mail e nível (**Usuário** ou **Admin**) e o código do autenticador de quem cadastra. O e-mail fica em minúsculas, e o de uma conta que já existe, também desativada (com mensagem própria), é recusado.
  - O sistema gera uma **senha provisória** (12 caracteres, sem letras e números que se confundem), mostrada **uma vez só**, para o super admin passar em mãos ou por telefone. O primeiro login pede a senha da pessoa (tela "Crie a sua senha") e depois o cadastro do autenticador, como a senha inicial do `make conta`.
  - A pessoa nova começa com todas as telas e todas as empresas: o super admin ajusta em **Telas** e **Empresas** antes de passar a senha.
  - O **Nível** muda entre Usuário e Admin, com o código do autenticador, e vale no próximo clique da pessoa; as telas e as empresas dela continuam como estavam. A janela mostra o nível de hoje, e o botão diz para qual muda. Ninguém muda o próprio nível nem o de um super admin, e o último admin ativo não é rebaixado (Regra 5).
  - **Super admin não nasce nem é dado pela tela:** continua só pelo comando do servidor (`make definir-nivel`).
  - **Remover** (10/12/2026, pedido do Bruno: "quero ter a opção de remover usuário também"): o botão **Remover** de cada linha, só do super admin, pede o código do autenticador e **desativa** a conta, sem apagar. A pessoa perde o acesso no próximo clique, as sessões abertas caem (Regra 4) e ela some da lista; o que fez continua no histórico, com o nome dela. Ninguém remove a própria conta nem a de um super admin, e o último admin ativo não sai (Regra 5): na linha dele o botão nem aparece. Um pedido de computador que a pessoa ainda esperava fica recusado. Fica em `record_events` (`userRemoved`: quem removeu e quem) e em `login_events` (`account_removed`). Para desfazer, `make reativar-conta EMAIL=...` no servidor devolve o acesso como estava: nível, telas, empresas e autenticador (`account_reactivated`).
  - Cada cadastro e cada troca ficam no histórico (`record_events`, `userCreated` e `userRole`: quem fez, quem, de qual para qual nível) e no registro de acesso da pessoa (`login_events`, `account_created` e `role_changed`, sem contar como erro de login).
- **Senha inicial de primeiro acesso** (pedido do Bruno, 25/11/2026): a conta da equipe nasce com uma senha inicial (`create_user.py --primeiro-acesso`, ou `make conta` no servidor), que vale só para o primeiro login:
  - depois da senha inicial, a tela **"Crie a sua senha"** pede a senha nova duas vezes, com a mesma regra de força de sempre, e diz para anotá-la num lugar seguro;
  - `POST /auth/token` devolve `password_change_required`, e `POST /auth/password/initial`, com o token parcial, troca a senha e devolve um token parcial novo;
  - a senha nova não pode ser igual à inicial, e a inicial deixa de valer na hora;
  - depois, o login segue como o de qualquer conta nova: o cadastro do autenticador, os códigos de recuperação e o primeiro computador liberado sozinho;
  - antes da troca, nada abre, no servidor também: o cadastro do autenticador, o código e a sessão respondem 403.
- **Recuperar a senha esquecida** (06/12/2026, decisão do Bruno): na tela de login, **Esqueci minha senha** pede o e-mail e avisa (no sino) quem pode redefinir a senha da pessoa: admins e super admins para a de um usuário, só super admins para a de um admin. A resposta é sempre a mesma, exista o e-mail ou não, e o mesmo pedido avisa uma vez por hora. Em **Acessos → Pessoas e telas**, o botão **Senha** gera uma senha provisória (12 caracteres, sem letras e números que se confundem), mostrada **uma vez só**, para o admin passar em mãos ou por telefone; pede o código do autenticador de quem redefine. A senha esquecida deixa de valer na hora, as sessões abertas da pessoa caem, e no próximo login ela cria a dela e digita o código do autenticador de sempre. Mesma regra das telas: admin redefine a de usuário, super admin também a de admin, ninguém a própria nem a de um super admin. E mais (revisão de 07/12): quem vê só algumas empresas não redefine a de quem vê outras, e a de quem ainda não tem autenticador só o super admin redefine. O aviso do sino não afirma que foi a pessoa que pediu (o pedido é anônimo) e manda confirmar com ela por um canal conhecido; o de super admin aponta para o comando do servidor.
- **Redefinir a senha pelo servidor** (26/11/2026): `make redefinir-senha EMAIL=...` (`backend/scripts/redefinir_senha.py`) continua, e é o caminho para a senha de um super admin. A senha nunca é mostrada: só o hash fica no banco.
  - o comando pede no terminal uma **senha provisória**, com a mesma regra de força, que o administrador passa à pessoa por um canal seguro;
  - a provisória entra no lugar da senha esquecida (que deixa de valer na hora) e marca `mustChangePassword`: o próximo login passa pela mesma tela **"Crie a sua senha"** da senha inicial, que diz "Sua senha foi redefinida", e a senha nova não pode ser igual à provisória;
  - **o autenticador continua:** depois da senha nova vem o código do app de sempre, sem cadastrar de novo. Perdeu também o celular? `reset_mfa.py`, à parte;
  - os computadores liberados continuam; as sessões abertas da conta caem (os tokens de renovação são revogados);
  - fica em `login_events` como `password_reset`, sem e-mail nem IP, então não conta como tentativa errada de login. Confirme quem pediu antes de rodar.
  - o token parcial do login leva uma marca da senha com que foi emitido (HMAC com a chave do servidor): quem entrou com a senha esquecida nos 5 minutos antes da redefinição não consegue trocar a provisória pela dele.
- **MFA (TOTP) obrigatório** para quem entra por e-mail e senha, em todos os papéis (`admin` e `financeiro`):
  - no primeiro login, a pessoa cadastra o MFA antes de qualquer outra tela: `POST /auth/mfa/setup` devolve uma chave nova a cada pedido e o QR code, e `POST /auth/mfa/setup/confirm` prova o cadastro com o primeiro código e abre a sessão;
  - `POST /auth/token` devolve um token parcial (`mfa_pending`, 5 min);
  - `POST /auth/token/mfa` com o código de 6 dígitos emite o par de tokens;
  - um código já aceito não vale de novo;
  - 10 códigos de recuperação de uso único, guardados só como hash, que aparecem uma vez no fim do cadastro;
  - a sessão só nasce depois do segundo fator, e conta sem MFA não renova sessão antiga.
- **Navegador liberado** ([ADR 0022](../architecture/adr/0022-navegador-liberado-por-cookie.md)): depois da senha e do autenticador (ou do retorno do Google e da Microsoft), a conta só entra pelos **computadores (navegadores) que um admin liberou**. Pedido do Bruno em 17/11/2026, inspirado no SurveyMonkey:
  - o navegador é reconhecido por um cookie aleatório (`financeiro_navegador`, `HttpOnly`, 400 dias); o banco guarda só o hash dele, o nome do navegador ("Chrome no Windows") e o IP **mascarado**, só para o admin reconhecer o computador. O IP não decide nada: o roteador troca o IP dos computadores;
  - o **primeiro navegador** de cada conta é liberado sozinho: no cadastro do autenticador ou, nas contas que já existiam, no primeiro login depois da entrega;
  - num navegador novo, a pessoa passa senha e código e vê **"Computador ainda não liberado"**, sem sessão. O pedido aparece para os **outros admins** no sino e na tela **Acessos** (só admin), com **Liberar** e **Recusar**. Depois de liberado, ela entra de novo normalmente;
  - quem cadastra o autenticador de novo (celular perdido) num navegador novo vê os códigos de recuperação e, em seguida, o aviso: o navegador continua precisando da liberação;
  - **Revogar** (aba Liberados) tira a liberação e encerra as sessões da conta; se a pessoa tentar entrar por aquele navegador, vira pedido de novo;
  - vale para **todos os papéis, menos o super admin** (o desenvolvedor, provisório: entra com senha e autenticador em qualquer computador, sem liberação; 19/11/2026). Admin não libera o próprio computador; sem outro admin, `backend/scripts/liberar_navegador.py --email` libera pelo servidor;
  - o interruptor `DEVICE_APPROVAL_ENABLED` (ligado por padrão) só fica desligado na demonstração.
- **Sessão:**
  - access token de 15 min, só em memória;
  - refresh token de 7 dias em cookie `HttpOnly; Secure; SameSite=Strict`, rotativo e com detecção de reuso (`family_id`);
  - **2 horas sem uso derrubam a sessão** (`SESSION_IDLE_MINUTES`, padrão 120): o refresh parado há mais que isso é recusado e a família cai. Enquanto a pessoa mexe na tela (clique, tecla, rolagem), a tela renova a cada 10 minutos, mesmo sem pedido ao servidor. Já caída, o próximo clique volta ao login;
  - logout revoga o refresh.
- **Reautenticação com MFA** para ações críticas:
  - gerar a planilha com chave Pix completa;
  - confirmar baixa;
  - desfazer baixa pelo P+ Connect (fase 4, 07/12: só admin e super admin, com o código do autenticador a cada vez; quem não é admin recebe 403 "Só um administrador desfaz uma baixa"; regra provisória até a Q71);
  - criar ou girar conta de serviço.
- **Troca de senha** exige a senha atual, revoga as outras sessões e avisa o dono.
- **Papéis** (três níveis desde 19/11/2026, [ADR 0023](../architecture/adr/0023-tres-niveis-de-acesso-e-telas-por-pessoa.md)):
  - `financeiro` (na tela, **Usuário**): usuário principal; não libera computador nem bloqueia tela;
  - `admin`: tudo, mais liberar computadores, **bloquear telas dos usuários** (Acessos > Pessoas e telas), usuários, contas de serviço e a tela "Auditoria";
  - `superadmin` (**Super admin**): tudo do admin, mais bloquear telas de admin, **cadastrar pessoas e mudar o nível** (Usuário ou Admin, desde 07/12), **remover pessoas** (desde 10/12) e a tela **Demandas** ([demandas](demandas.md)). Provisório, até o fim do desenvolvimento.
- **Telas bloqueadas por pessoa:** as de `SCREENS` em `backend/core/permissions.py`: Contas a pagar, Contas a receber, Conferência do Connect (desde 08/12), Notas e RPA, Conferência bancária, Divergências, os relatórios e Cadastros. A tela bloqueada some do menu, não abre pelo endereço ("Tela não liberada") e a API recusa (403). Início, busca, avisos e Abrir demanda ficam para todos; o Início só não traz os avisos que levam a uma tela bloqueada (Ajuste de 08/12).
- **Permissões finas** por usuário, em `user_permissions`: `confirm_payment`, `download_payment_sheet` e `manage_service_clients`. Por padrão, `financeiro` tem as duas primeiras e `admin` tem todas.
- **Tela "Auditoria"** (só admin): linha do tempo com filtro por usuário, lote, projeto, tipo e período, por cursor.

## Regras

1. Papel e permissões são lidos do banco a cada requisição: promover, rebaixar ou desativar vale na hora.
2. Toda rota checa papel ou permissão como dependência na assinatura (`Depends(require_role(...))`), nunca com `if` solto.
3. Recurso que a pessoa não deve saber que existe (lote de outro projeto, comprovante de outro lote) → **404**. **403** só quando ela sabe que existe, mas não pode agir.
4. Desativar a conta revoga todos os refresh tokens dela.
5. O último `admin` ativo não pode ser rebaixado nem desativado (pela tela, desde 07/12; super admin não conta, porque é provisório).
6. Toda troca de papel ou de permissão grava quem fez, o antes e o depois. Hoje isso fica em `record_events` (`userRole`, `userScreens`, `userCompanies`, `userPassword`, `userCreated`, `userRemoved`), no lugar do `role_change_logs` do desenho inicial (Ajuste de 07/12).
7. **Auditoria append-only** (sem `UPDATE` nem `DELETE` pela aplicação; `REVOKE` na role do Postgres). O autor é FK com `RESTRICT`. As tabelas e o que cada uma grava:

| Tabela | Grava |
|---|---|
| `finance_audit_events` | lote criado, parte enviada, comprovante descartado ou restaurado, lote confirmado, cancelado; baixa pedida ao Connect e resposta |
| `pii_access_logs` | cada chave Pix completa recebida do Connect e entregue a alguém (planilha) |
| `export_logs` | cada planilha ou CSV com dado pessoal |
| `role_change_logs` | troca de papel ou permissão |
| `service_client_logs` | conta de serviço criada, girada ou desativada (sem o segredo) |

O `integration_call_logs` (cada chamada da integração com o Connect, sem corpo) **não** é desta lista: é registro operacional, apagado em até 90 dias (Ajuste de 07/12).

8. Nenhum dado pessoal no log técnico: chave Pix, nome lido do comprovante e texto do PDF nunca entram.
9. Rate limit (Redis):
   - `/auth/token`: 5/min por IP e 10 falhas/h por e-mail **na mesma rede** (o IP mascarado, /24 ou /48), contadas em `login_events` para valerem depois de um restart e tratarem igual e-mail com e sem conta;
   - `/auth/token/refresh`: 60/min por IP, porque o access token só vive em memória e cada recarga de página renova;
   - `/auth/token/mfa`: 5/min;
   - `/auth/sso/*`: 20/min por IP;
   - 10 erros seguidos de MFA bloqueiam a conta por 15 minutos, mesmo com o código certo.
10. Headers de segurança e `/docs` e `/openapi.json` desligados em produção, desde o primeiro commit.
11. Gravar o último login (data, IP, user-agent).

## Casos negados

| Situação | HTTP | `detail` |
|---|---|---|
| Sem token ou token expirado | 401 | (padrão do login) |
| Esqueci minha senha com e-mail que não existe ou conta inativa | 204 | (a mesma resposta do e-mail que existe) |
| Mais de 5 pedidos de senha nova por hora do mesmo IP | 429 | (padrão do limite) |
| Redefinir a própria senha em Acessos | 409 | Para a sua senha, peça a outro administrador |
| Admin redefine a senha de outro admin, ou alguém a de um super admin | 409 | Você não pode redefinir a senha desta pessoa |
| Redefinir a senha com o código do autenticador errado | 422 | Código de verificação inválido |
| Senha, Cadastrar pessoa, Nível ou Remover por quem não tem autenticador (entrou por Google ou Microsoft) | 403 | Para isso, cadastre o autenticador: ele pede o código de novo a cada vez |
| Admin que vê só algumas empresas redefine a senha de quem vê outras | 409 | Essa pessoa vê empresas que você não vê: peça a quem vê todas |
| Admin redefine a senha de quem ainda não tem autenticador | 409 | Essa pessoa ainda não tem autenticador: peça ao super admin para redefinir |
| Quem não é admin pede para redefinir uma senha | 403 | (padrão das rotas de admin) |
| Admin ou usuário cadastra, remove ou muda o nível de uma pessoa | 403 | Só o super admin cadastra, remove e muda o nível das pessoas |
| Cadastrar com o e-mail de uma conta ativa (também em maiúsculas) | 409 | Já existe uma pessoa com este e-mail |
| Cadastrar com o e-mail de uma conta desativada (removida) | 409 | Esse e-mail é de uma conta removida. Para usar de novo, peça a reativação pelo comando do servidor |
| Cadastrar sem nome | 422 | Informe o nome da pessoa |
| Nome com mais de 120 caracteres | 422 | O nome pode ter até 120 caracteres |
| E-mail sem @ ou sem domínio | 422 | E-mail inválido |
| Cadastrar ou mudar para Super admin, ou um nível que não existe | 422 | Escolha o nível: Usuário ou Admin |
| Cadastrar ou mudar o nível com o código do autenticador errado | 422 | Código de verificação inválido |
| Mudar o próprio nível | 409 | Peça a outro super admin para mudar o seu nível |
| Mudar o nível de um super admin | 409 | O nível de um super admin só muda pelo comando do servidor |
| Mudar o nível de quem não existe ou está inativo | 404 | Pessoa não encontrada |
| Rebaixar o último admin ativo para Usuário | 409 | Não é possível remover o último administrador |
| Remover a própria conta | 409 | Peça a outro super admin para remover a sua conta |
| Remover um super admin | 409 | Um super admin não é removido pela tela |
| Remover o último admin ativo | 409 | Não é possível remover o último administrador |
| Remover com o código do autenticador errado | 422 | Código de verificação inválido |
| Remover quem não existe ou já foi removido | 404 | Pessoa não encontrada |
| E-mail ou senha errados, ou conta desativada | 401 | E-mail ou senha incorretos |
| Conta desativada com token de acesso ainda válido | 401 | (padrão do login) |
| Código MFA errado ou token parcial vencido | 401 | Código de verificação inválido |
| Cadastrar MFA numa conta que já tem | 409 | O MFA já está cadastrado |
| Cadastrar o autenticador, mandar o código ou abrir a sessão com a senha inicial ainda por trocar | 403 | Troque a senha inicial antes de continuar |
| Senha nova igual à inicial | 422 | A senha nova precisa ser diferente da senha inicial |
| Senha nova fraca | 422 | Senha precisa ter... (o que falta, numa frase) |
| Trocar a senha inicial que já foi trocada, ou numa conta sem senha inicial | 409 | A senha inicial já foi trocada. Entre de novo. |
| Usar um token parcial do login emitido antes de a senha mudar (redefinida, ou a inicial já trocada) | 401 | Código de verificação inválido |
| Senha nova e a repetição diferentes (só na tela) | — | As duas senhas não são iguais. Digite de novo. |
| SSO sem as chaves do provedor | 303 para `/login?erro=sso_indisponivel` | Esse login ainda não está disponível. Use e-mail e senha. |
| SSO de quem não tem conta ativa no Financeiro | 303 para `/login?erro=sso_conta` | Essa conta não tem acesso ao Financeiro. Fale com o administrador. |
| SSO cancelado, com estado errado ou token recusado | 303 para `/login?erro=sso_falhou` | Não foi possível entrar por essa conta. Tente de novo ou use e-mail e senha. |
| Senha e código certos num navegador ainda não liberado (pedido novo ou esperando) | 403 | Este computador ainda não está liberado. O pedido foi para o administrador; quando ele liberar, entre de novo. |
| Senha e código certos num navegador recusado | 403 | O administrador não liberou este computador. Fale com ele. |
| Navegador não liberado no retorno do Google ou da Microsoft | 303 para `/login?erro=navegador_pendente` (ou `navegador_recusado`) | as mesmas mensagens acima |
| Admin libera o próprio computador | 409 | Peça a outro administrador para liberar este computador |
| Liberar o que já está liberado, ou recusar o que não está esperando | 409 | Esse pedido já foi decidido. Atualize a lista. |
| Revogar um navegador que não está liberado | 409 | Só se revoga um navegador liberado. Atualize a lista. |
| Liberar, recusar ou revogar um navegador que não existe | 404 | Navegador não encontrado |
| Tela Acessos (`/admin/navegadores`) sem ser admin | 403 | Acesso de administrador é necessário |
| Pessoas e telas (`/admin/pessoas`) sem ser admin | 403 | Acesso de administrador é necessário |
| Rota de uma tela bloqueada para a pessoa | 403 | Esta tela não está liberada para você. Fale com o administrador. |
| Mudar as próprias telas | 409 | Peça a outro administrador para mudar as suas telas |
| Admin muda telas de outro admin ou do super admin | 409 | Você não pode mudar as telas desta pessoa |
| Tela que não existe na lista | 422 | Tela desconhecida |
| Mudar telas de quem não existe ou está inativo | 404 | Pessoa não encontrada |
| Excesso de tentativas | 429 | Muitas tentativas — aguarde alguns minutos |
| Papel sem a permissão da ação | 403 | Seu perfil não permite essa ação |
| Rebaixar ou desativar o último admin | 409 | Não é possível remover o último administrador |
| Trocar a senha sem a senha atual correta | 422 | A senha atual não confere |
| Senha fraca | 422 | (validação, mesma regra do Connect) |

## Critérios de aceite

- [x] Só o super admin cadastra pessoa: a senha provisória sai uma vez, a pessoa entra com ela e o sistema pede a senha dela antes do autenticador; e-mail repetido, e-mail inválido, nome vazio, Super admin e código errado são recusados sem cadastrar nada (`test_add_people.py`, E2E `cadastrar-pessoas.spec.ts`).
- [x] Só o super admin muda o nível, entre Usuário e Admin, e vale no próximo clique; o próprio e o de um super admin são recusados, e o admin não vê os botões (`test_add_people.py`, E2E `cadastrar-pessoas.spec.ts`).
- [x] Só o super admin remove: a pessoa sai no próximo clique, as sessões caem, a senha não entra mais e o e-mail não serve para outro cadastro; a própria conta, a de um super admin, a do último admin e o código errado são recusados sem mudar nada, e o admin não vê o botão. `make reativar-conta` devolve o acesso (`test_remover_pessoa.py`, E2E `cadastrar-pessoas.spec.ts`).
- [x] Esqueci minha senha avisa quem pode redefinir, sem dizer se o e-mail existe e sem repetir o aviso na mesma hora (`test_forgetting_the_password_warns_who_can_reset_it_and_says_nothing_else`).
- [x] Em Acessos, a senha provisória sai uma vez, a esquecida deixa de valer e o próximo login pede a senha nova; código errado, a própria senha e a de quem o admin não pode mexer são recusados (`test_password_reset.py`, E2E `recuperar-senha.spec.ts`).
- [x] O primeiro login de um usuário novo cai no cadastro do MFA e não chega a nenhuma outra tela antes disso.
- [x] Com a senha inicial, o primeiro login pede a senha nova antes do autenticador; a inicial deixa de valer, e nada abre antes da troca (`backend/tests/test_senha_inicial.py`, `frontend/e2e/login.spec.ts`).
- [x] Com a senha redefinida (`make redefinir-senha`), o login pede a senha nova antes do código; a esquecida e a provisória deixam de valer, o autenticador continua, nada abre antes da troca e as sessões abertas caem (`backend/tests/test_redefinir_senha.py`, `frontend/e2e/login.spec.ts`).
- [ ] Gerar a planilha com chave completa pede o código MFA de novo.
- [x] Desativar um usuário derruba a sessão dele no próximo refresh.
- [x] Reapresentar um refresh já usado revoga a família inteira.
- [x] Rebaixar ou remover o único admin é recusado com 409 (`test_the_last_admin_is_not_demoted`, `test_the_last_admin_is_not_removed`).
- [ ] A tela Auditoria mostra criação, confirmação e cancelamento de lote e cada download de planilha, com autor.
- [x] Teste de schema: nenhuma coluna de CPF nem de chave Pix em claro no banco do Financeiro (exceção: `payable_items.pix_masked`, a chave do respondente de incentivo já mascarada; veja o ADR 0004).
- [ ] Toda rota tem teste sem token, com token expirado, com papel sem permissão e com conta inativa.
- [x] O primeiro navegador de uma conta entra direto, e o banco guarda só o hash do cookie dele.
- [x] Num navegador novo, senha e código certos não abrem sessão: aparece "Computador ainda não liberado", e os outros admins recebem um aviso, uma vez só.
- [x] Depois que outro admin libera em Acessos, o mesmo navegador entra; o admin não libera o próprio computador: no pedido dele, a tela mostra "É o seu computador: outro administrador libera." no lugar do botão Liberar.
- [x] Revogar encerra as sessões, e revogar tudo não faz o próximo navegador entrar sozinho.

## Onde está no código

- Destino: `backend/api/auth.py`, `backend/services/auth.py`, `backend/services/mfa.py`, `backend/services/sso.py`, `backend/core/crypto.py`, `backend/core/security.py`, `backend/core/permissions.py`, `backend/models/user.py`, `backend/services/audit.py`, `backend/api/audit.py`
- Frontend: `frontend/src/app/login/`, `frontend/src/app/admin/auditoria/`, `RequireAuth`
- Navegador liberado: `backend/services/browsers.py`, `backend/api/browsers.py`, `backend/models/trusted_browser.py`, `frontend/src/app/(app)/acessos/`, o passo `WaitingStep` em `frontend/src/app/login/MfaSteps.tsx`
- Testes: `backend/tests/test_auth.py`, `test_mfa.py`, `test_navegador_liberado.py`, `test_permissions.py`, `test_audit.py`; `frontend/e2e/navegador-liberado.spec.ts`
- Referência no Connect: `api/auth.py`, `services/auth.py`, `core/permissions.py`, `services/audit.py`

## Ajustes

- 2026-12-07 (**`integration_call_logs` sai da auditoria append-only**, fase 5 da integração com o Connect): a tabela estava na lista da regra 7, mas o que ela guarda (direção, rota sem ids, HTTP, duração e `requestId` de cada chamada ao Connect) serve para acompanhar a integração, não para provar quem fez o quê. Ela não tem autor nem dado pessoal. A aplicação apaga as linhas antigas (as leituras que deram certo em 7 dias, o resto em 90), como o inventário de dados promete, então a role da app **não** recebe o `REVOKE UPDATE, DELETE` nela. Quem fez cada baixa continua em `finance_audit_events`, e cada chave Pix entregue, em `pii_access_logs`. Spec dono: [integracao-com-o-connect](integracao-com-o-connect.md), Ajuste da fase 5.
- 2026-12-07 (**cadastrar pessoas e definir o nível pela tela**, pedido do Bruno: "eu quero fazer um jeito para cadastrar novos usuários e que eu possa definir os níveis de usuário deles" e "só super admins podem cadastrar novos usuários"). Muda o que estava no Ajuste de 19/11 ("não há tela para trocar nível"). Detalhes resolvidos do jeito mais seguro:
  - a tela dá só **Usuário** e **Admin**, como o `make conta` (que só aceita esses dois); o super admin é provisório e continua só pelo `make definir-nivel`;
  - a conta nasce com **senha provisória gerada pelo sistema**, como na redefinição de 06/12, e não com uma senha digitada pelo super admin: ninguém escolhe a senha de outra pessoa, e ela aparece uma vez só;
  - cadastrar e mudar o nível pedem o código do autenticador de quem faz, como Senha e Confirmar baixa; trocar telas e empresas continua sem código;
  - o e-mail de uma conta desativada também é recusado: reativar não é cadastrar de novo (não há reativação pela tela);
  - a regra "não rebaixar o último admin" vale pela tela (corrigido na revisão, abaixo).

- 2026-12-07 (**revisão da entrega de senha e cadastro**, 3 revisores):
  - **o autenticador é obrigatório** em Senha, Cadastrar pessoa e Nível: quem entrou por Google ou Microsoft sem ele recebe 403. A exceção da Q20 vale só para a baixa, como já dizia o Ajuste de 04/12 (`api/reauth.py`: `check_code` é o da baixa, `require_code` o das ações de admin);
  - as recusas de dado (nome, e-mail, nível, e-mail repetido, a própria pessoa, o último admin) vêm **antes do código**, que não é gasto à toa num erro de digitação, como no Confirmar baixa;
  - na redefinição, quem vê só algumas empresas não redefine a de quem vê outras (senão ganharia o acesso dela), e a de quem ainda não tem autenticador só o super admin redefine (quem segura a senha provisória cadastraria o próprio autenticador);
  - o último admin ativo não é rebaixado (Regra 5), e a troca de nível fica em `record_events` (`userRole`), no lugar do `role_change_logs` da Regra 6;
  - Esqueci minha senha grava o pedido também quando o e-mail não existe, para o tempo da resposta não dizer se a conta existe; o aviso tem título neutro ("Pedido de senha nova para…, feito na tela de login"), manda confirmar com a pessoa e indica o botão **Senha**; o de super admin aponta para `make redefinir-senha`;
  - **limite conhecido:** depois de redefinir a senha, o token de acesso de quem já estava dentro continua valendo até vencer (15 min); só o refresh cai na hora. Já era assim no `make redefinir-senha`.

- 2026-12-06 (**recuperar a senha esquecida**, pedido e decisão do Bruno): entre o pedido no login com o admin, a troca sozinha com o autenticador e o link por e-mail, o Bruno escolheu **pedido no login + admin**. Não depende de e-mail (o Financeiro ainda não manda) e mantém uma pessoa conferindo quem pediu. O pedido fica em `login_events` (`password_reset_requested`, sem e-mail nem IP, não conta como erro de login) e a redefinição em `login_events` (`password_reset`) e no histórico de Acessos (`record_events`, `userPassword`: quem redefiniu a de quem).

- 2026-12-04 (**planilha de pagamento da conta Do Connect**, revisão da fase 3): a planilha com a chave Pix completa pede o autenticador de novo, e quem entrou por Google ou Microsoft sem ele não a baixa (403); a exceção da Q20 vale só para a baixa. A reautenticação dentro da sessão (Confirmar baixa e planilha) responde 422 ao código errado, não 401: com 401 a tela renovava a sessão, mandava o mesmo código de novo e contava duas tentativas (o login continua com 401). A auditoria da planilha é o histórico da conta (quem gerou, quando, quantas chaves) mais a trilha do titular no Connect (`onBehalfOf`), no lugar do `export_logs` e do `pii_access_logs` do desenho anterior; quem baixa é quem tem a tela Contas a pagar e vê todas as empresas, no lugar do `download_payment_sheet` ([spec pagamentos-a-pagar](pagamentos-a-pagar.md), Ajustes de 04/12).

- 2026-10-21: login por e-mail, como manda [handoff/06 §1](../handoff/06-seguranca-e-lgpd.md). O [handoff/04](../handoff/04-banco-de-dados.md) diz para copiar os models do Connect com login por CPF. Conflito registrado em [perguntas-abertas](../planning/perguntas-abertas.md) (Q10).
- 2026-11-03: Q10 fechada (PF-4): login por e-mail + senha, com SSO Google ou Microsoft como alternativa no primeiro fator e TOTP depois nos dois casos. Sem CPF no Financeiro.
- 2026-11-03: primeira entrega só com e-mail + senha, sessão e limites. Faltam MFA e reautenticação, SSO, troca e recuperação de senha, papéis e auditoria. **Nada vai para a `main` antes do MFA.** O limite por IP ainda é em memória: passa para Redis quando a API tiver mais de uma instância.
- 2026-11-03: MFA TOTP entregue. O reset ainda é por script (`backend/scripts/reset_mfa.py`), sem aviso ao dono: a tela de administração vem com a entrega de usuários. A reautenticação com MFA nasce junto com as ações críticas, que ainda não existem. Faltam também SSO, troca e recuperação de senha, papéis e auditoria.
- 2026-11-03: corrige o registro da Q10 acima (Bruno): o TOTP do Financeiro vale só para e-mail e senha. No SSO, o segundo fator é o do Google ou da Microsoft, sem etapa extra aqui. A entrega de SSO precisa definir como essa pessoa se reautentica nas ações críticas e liberar a sessão de quem não tem TOTP.
- 2026-11-03: SSO entregue, com os botões na tela de login. A sessão guarda que veio do provedor (`refresh_tokens.viaSso`), e só ela dispensa o TOTP. Falta definir a reautenticação de quem entra por SSO nas ações críticas, que ainda não existem. O login real depende de registrar o app no Google e na Microsoft.
- 2026-10-21: segregação de funções (quem envia o lote não confirma a baixa acima de um valor) fica como pergunta aberta Q8 até o PO definir o valor.
- 2026-11-05: PF-52. O `starlette` 0.48 não limita formulário urlencoded (PYSEC-2026-249). Enquanto o FastAPI não sobe, qualquer pedido em `/auth/*` com corpo acima de 16 KB recebe 413 ("Pedido grande demais"), contado nos bytes recebidos e não só no `Content-Length`. O `--ignore-vuln` do `security.yml` continua até a atualização do FastAPI (feita em PR próprio, combinada com o Connect).
- 2026-11-06: PF-52 fechado. FastAPI 0.162.0 e starlette 1.10.0 ([ADR 0011](../architecture/adr/0011-fastapi-e-starlette-novos-fora-da-versao-do-connect.md)): o `pip-audit` passa **sem nenhum `--ignore-vuln`**, e os 6 avisos que eram ignorados (todos do starlette 0.48.0) saíram. O limite de 16 KB em `/auth/*` **continua**, como segunda camada: custa uma checagem por pedido e vale mesmo se alguém voltar a um starlette sem o limite do formulário.
- 2026-11-05: PF-49. Primeiro login por SSO liga a conta ao identificador fixo pelo e-mail; contas já cadastradas se ligam sozinhas no próximo login. Se a conta já está ligada a outra pessoa do mesmo provedor, o login é recusado como "sem conta" (e-mail reaproveitado). Para trocar a pessoa de uma conta, hoje é preciso apagar a linha em `sso_identities`; a tela de administração vem com a entrega de usuários.
- 2026-11-17 (**sem os botões do Google e da Microsoft**, pedido do Bruno): a tela de entrada fica só com **e-mail e senha**, como a demonstração já estava desde 16/11. O login por SSO continua no backend (`/auth/sso/{google|microsoft}/start`), desligado enquanto o app não for registrado nos provedores, e quem chegar pelo endereço lê o aviso de sempre. Muda o que a Q10 tinha fechado (SSO como alternativa): para voltar, os botões voltam à tela; decisão do PO.
- 2026-11-17 (**navegador liberado**, pedido do Bruno, [ADR 0022](../architecture/adr/0022-navegador-liberado-por-cookie.md)): depois do autenticador, a conta só entra pelos navegadores que um admin liberou na tela **Acessos**; o primeiro é liberado sozinho. Escolhas dele: o navegador, e não o IP (o roteador troca o IP); vale para todos, admin incluído, liberado por outro admin; pedido pela tela, e não código de liberação. Migration `f3b5d7e9a1c2`. Prazo de guarda dos registros: Q57.
- 2026-11-19 (**três níveis de acesso e telas por pessoa**, Bruno: "Eu quero trabalhar em três níveis de acessos diferentes no sistema: o admin, que pode aprovar acessos em outras máquinas, e o usuário que não pode aprovar, e o super admin; e o admin pode restringir telas para o usuário também. O super admin vai ter tudo, só que ele vai ter uma tela que ele recebe demandas para mudanças do sistema"; [ADR 0023](../architecture/adr/0023-tres-niveis-de-acesso-e-telas-por-pessoa.md)): papéis `superadmin`, `admin` e `financeiro` (Usuário). **Qualquer admin libera o computador do super admin** (Bruno: "essa posição de superadmin é temporária até o desenvolvimento do projeto"). Em **Acessos > Pessoas e telas**, o admin desmarca as telas que cada usuário não usa; o super admin faz o mesmo com os admins. A trava vale no servidor: a rota da tela bloqueada responde 403, e a busca geral tira os grupos dela. Não há tela para trocar nível: `make definir-nivel EMAIL=... NIVEL=superadmin`. A tela Demandas, só do super admin, está em [demandas](demandas.md).
- 2026-11-19 (**super admin sem liberação de computador**, Bruno: "o acesso de super admin não precisa ter liberação, ele é para o desenvolvedor, que no caso sou eu"): o super admin entra em qualquer navegador depois da senha e do autenticador, sem virar pedido em Acessos; `login_events` grava o motivo `browser_superadmin`. Admin e usuário continuam com a liberação ([ADR 0022](../architecture/adr/0022-navegador-liberado-por-cookie.md), [ADR 0023](../architecture/adr/0023-tres-niveis-de-acesso-e-telas-por-pessoa.md)).
- 2026-11-23 (**PF-53, quem é de fora não trava o login de outra pessoa**, Bruno): as 10 falhas/h passam a contar por e-mail e rede juntos. Antes, bastava saber o e-mail para deixar a pessoa uma hora sem entrar, mesmo com a senha certa. Um ataque de muitas redes fica no limite de 5 tentativas por minuto de cada IP, e a conta continua protegida pelo autenticador e pelo computador liberado.
- 2026-11-25 (**senha inicial de primeiro acesso**, Bruno: "eu quero que para todos eles coloque essa senha inicial [...] e apenas para o primeiro acesso, depois eu peço para eles trocarem para uma própria e para eles anotarem, depois disso ele vai para as opções normais de cadastro que nós já temos"): as contas da equipe nascem com uma senha inicial, a mesma para todas, e o primeiro login pede a senha nova antes do autenticador. A senha que ele mandou não tinha letra maiúscula; ele escolheu pôr o P maiúsculo em vez de abrir exceção na regra de força, que vale para a inicial e para a nova. A troca acontece antes do autenticador, com o token parcial do login (5 minutos), e não pede a senha inicial de novo: ela acabou de ser digitada. A inicial nunca vai para o repositório nem para os docs. Coluna `users.mustChangePassword`, migration `a7d3e5f9c2b4`. As 5 contas da equipe (2 com o nível Usuário e 3 admins) foram criadas no banco local e vão no pacote para o servidor ([ADR 0026](../architecture/adr/0026-banco-local-no-servidor-e-atualizacao-as-22h.md)).
- 2026-11-26 (**redefinir a senha**, pedido no deploy do servidor: "tem algum script para visualizar ou mudar a senha de algum usuário?"): ver a senha é impossível (só o hash fica no banco), e não havia como trocar a de quem esqueceu. `make redefinir-senha` reaproveita o passo da senha inicial (`mustChangePassword`, `POST /auth/password/initial`) com uma senha provisória, sem tela nova nem migration; o autenticador e os computadores liberados ficam, e as sessões caem. A mensagem da senha repetida continua dizendo "senha inicial" nos dois casos. A troca da própria senha pela pessoa, logada, e a recuperação por e-mail continuam fora.
- 2026-11-27 (**sessão de 2 horas sem uso**, reunião de 26/11; [transcrição](../transcricoes/2026-11-26-reuniao-de-testes-com-o-financeiro.md), R1): a Bruna pediu "pelo menos umas 2 horas", e o João concordou ("De ociosidade, então… está tranquilo"). No Connect, para administradores, são 15 minutos. Até aqui, a sessão só caía com os 7 dias do refresh. Agora o refresh parado há mais de 2 horas é recusado. A idade do token é o tempo sem uso, porque cada renovação cria um token novo. A tela renova a cada 10 minutos enquanto há clique, tecla ou rolagem, para ninguém perder o que está digitando.
- 2026-11-27 (**acesso por empresa**, Bruno; [registro](../transcricoes/2026-11-27-acesso-por-empresa.md), [ADR 0029](../architecture/adr/0029-acesso-por-empresa-com-filtro-central.md)): em **Acessos › Pessoas e telas**, cada pessoa ganha a coluna **Empresas** e o botão **Empresas**: **Todas as empresas (também as cadastradas depois)** ou **Só algumas**, com ao menos uma marcada. Rota `PUT /admin/pessoas/{id}/empresas` com `companyIds` (nulo = todas). Quem muda: as regras das telas (admin muda usuários, super admin também admins, ninguém muda as próprias), e só quem vê todas as empresas. Cada troca fica no histórico (`userCompanies`). Vale no próximo pedido da pessoa. **O que a pessoa restrita vê:** só as empresas liberadas em todas as telas, relatórios, planilhas, impressões e na busca; unidades, contas bancárias, extratos, fechamentos e os projetos dessas empresas (e os sem empresa). Acessar o que é de outra empresa responde 404 (ou 422 ao escolher num lançamento). Ela não usa os comprovantes e divergências do Connect (403), não recebe os avisos deles e não cadastra empresa nova. O super admin sempre vê todas.
- 2026-12-08 (**avisos do Início de tela bloqueada**, achado da revisão da Conferência do Connect): o Início continua para todos, mas o servidor não manda os avisos que levam a uma tela bloqueada para a pessoa ("3 contas a pagar vencidas" para quem tem Contas a pagar bloqueada, "N lançamentos do Connect esperando aprovação" para quem tem a Conferência do Connect bloqueada). O aviso levaria a "Tela não liberada", e o valor dele é dado da tela que ela não vê. Antes, o Início mandava todos. A Conferência do Connect entrou na lista de telas bloqueáveis (`conferencia-connect`).
- 2026-12-09 (**módulo sem tela liberada some do menu**, Bruno: "se o usuario não tiver acesso a nenhuma tela do modulo, ele não pode aparecer, exemplo se ele nao tiver acesso a nenhuma parte do relatorio não precisa mostrar o modulo"; [registro](../transcricoes/2026-12-09-passeio-acessos-e-menu.md)): o grupo do menu só aparece se a pessoa abre pelo menos uma tela dele; os itens "Em breve" não contam (`groupOpen` em `frontend/src/lib/nav.ts`). Em **Acessos › Pessoas e telas**, a lista longa de telas bloqueadas quebra a linha e os botões ficam lado a lado.
- 2026-12-10 (**remover pessoa pela tela**, pedido do Bruno: "quero ter a opção de remover usuário também"; [registro](../transcricoes/2026-12-10-remover-pessoa.md)). Detalhes resolvidos do jeito mais seguro:
  - **remover é desativar, não apagar:** o nome da pessoa está no histórico, nas baixas, nos lotes e na auditoria; apagar a conta quebraria esses registros. A conta removida fica com `status = inactive`, como a desativação que a Regra 4 já previa, e some da lista;
  - **só o super admin**, como cadastrar e mudar o nível (07/12), com o código do autenticador e as recusas antes do código;
  - o botão segue a regra do **Nível**: não a própria conta, não a de um super admin; o último admin ativo é recusado ao confirmar (Regra 5);
  - **desfazer só pelo servidor**, com `make reativar-conta`. A mensagem do cadastro com e-mail de conta removida já prometia "a reativação pelo comando do servidor", mas o comando não existia;
  - os dados da conta removida seguem a retenção da conta ("enquanto a conta existir", no inventário); o prazo para apagar é a Q91, do DPO. Quem remove (hoje só o super admin) está na Q61, da Vivi;
  - na revisão: uma remoção ou troca de nível por vez (trava `ultimo-admin`), para duas ao mesmo tempo não tirarem os dois últimos admins; o pedido de computador pendente da pessoa removida é recusado, para não ser liberado depois; a reativação fica só em `login_events` (`account_reactivated`), porque `record_events` pede quem fez, e o comando do servidor não tem.
