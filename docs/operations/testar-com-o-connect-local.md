# Testar com o P+ Connect rodando na máquina

O Financeiro e o Connect na mesma máquina, conversando pela rede Docker `pmais-integracao`, como no servidor ([ADR 0031](../architecture/adr/0031-integracao-com-o-connect-contrato-copiado-e-trava-de-escrita.md)). O Connect roda com **dados fictícios**. Nunca use dump do banco de produção do Connect: ele tem nome, telefone e chave Pix de gente de verdade (AGENTS.md, regra 9).

## Uma vez

1. A rede: `docker network create pmais-integracao`.
2. O Connect clonado ao lado (`Entrevistadores-Connect`), com o `backend/.env` dele preenchido. O `INTEGRATION_JWT_SECRET` precisa estar lá, senão as rotas de integração respondem 503.

## Subir o Connect

Na pasta do Connect:

```bash
docker compose -f docker-compose.yml -f docker-compose.integracao.yml up -d --build
```

- A API do Connect fica em `http://localhost:8000` e, na rede, em `http://connect-api-1:8000`. As telas ficam em `http://localhost:3000`.
- **Se o MinIO não baixar** (o `quay.io` passou a responder 401 sem login em 01/12/2026): acrescente um `-f` com um arquivo que troca só a imagem do `minio` por uma que já está na máquina (a do Financeiro, `cgr.dev/chainguard/minio`), com a checagem de saúde `bash -c "echo > /dev/tcp/127.0.0.1/9000"`.

## Dados fictícios

A imagem do Connect deixa os seeds de fora, de propósito. Para o teste, copie-os para o container e rode:

```bash
for f in seed_all.py seed_demo_profiles.py _seed_guard.py; do
  docker cp backend/scripts/$f entrevistadores-connect-api-1:/app/scripts/$f
done
MSYS_NO_PATHCONV=1 docker exec -w /app entrevistadores-connect-api-1 python scripts/seed_all.py
```

Use só o `seed_all.py`. O `seed_finance_demo.py` e o `seed_apresentacao.py` leem um PDF real de comprovantes.

## Conta de serviço do Financeiro

No container do Connect, só com os escopos de leitura:

```bash
MSYS_NO_PATHCONV=1 docker exec -w /app entrevistadores-connect-api-1 python scripts/create_service_client.py \
  create --client-id financeiro-local --name "Financeiro (local)" \
  --scopes projects:read,payables:read,interviewers:read,events:read
```

O segredo aparece uma vez: ele vai direto para o `backend/.env` do Financeiro, que o git ignora.

```
CONNECT_BASE_URL=http://connect-api-1:8000
CONNECT_CLIENT_ID=financeiro-local
CONNECT_CLIENT_SECRET=<o segredo>
CONNECT_WRITES_ENABLED=false
CONNECT_PROJECTS_SYNC_SECONDS=30
CONNECT_PAYROLL_ENABLED=true
CONNECT_PAYROLL_FROM=2026-12-01
```

Perdeu o segredo: `create_service_client.py rotate --client-id financeiro-local`.

## Subir o Financeiro na rede

Na pasta do Financeiro:

```bash
docker compose -f docker-compose.yml -f docker-compose.connect.yml up -d --build api frontend
```

## Conferir e ver os projetos

1. **Conferência só de leitura:**

   ```bash
   docker compose exec api python scripts/connect_prod_check.py
   ```

   Ela mostra os escopos, os projetos (quantos com cliente), itens a pagar, adiantamentos, saldo, orçamento, situação fiscal e o feed.
2. **Ver os projetos:**
   - Em Cadastros → Projetos, **Atualizar do Connect** traz os projetos, sem empresa (04/12). O aviso diz o que ficou de fora (número igual a um projeto daqui) e por quê.
   - A busca a cada 30 s (`CONNECT_PROJECTS_SYNC_SECONDS`) traz sozinha o projeto que você criar ou editar nas telas do Connect.
   - Complete o cadastro (cliente, unidade e centro de custo): a empresa do projeto passa a ser a da unidade.
3. **Ver a folha em Contas a pagar** (03/12): com `CONNECT_PAYROLL_ENABLED=true` e com **unidade** e **centro de custo** preenchidos no projeto em Cadastros, a mesma busca de 30 s traz as entrevistas a pagar do projeto, um lançamento por data de pagamento, para a **Conferência do Connect** (desde 08/12); **Aprovar lançamento** lá cria a conta **Do Connect**. É preciso ter ativos o plano de contas **006.047** e a forma de pagamento **PIX**; sem eles, o log da API diz "Folha do Connect parada". Só entra o que o Connect lançou a partir de `CONNECT_PAYROLL_FROM`; vazia, a folha não roda. O histórico da conta mostra o que a folha fez, com "P+ Connect" como autor.

## Eventos do Connect (fase 2)

O webhook, o feed e a conferência diária ([ADR 0032](../architecture/adr/0032-eventos-do-connect-aviso-guardado-e-conferencia-em-divergencias.md)):

1. No `.env` da API do Connect local, `INTEGRATION_WEBHOOK_ALLOWED_HOSTS=financeiro-api-1` (o nome da API do Financeiro na rede), e suba a API do Connect de novo.
2. Cadastre o destino do webhook, no container do Connect:

   ```bash
   MSYS_NO_PATHCONV=1 docker exec -w /app entrevistadores-connect-api-1 python scripts/create_service_client.py      webhook-set --client-id financeiro-local --url http://financeiro-api-1:8000/integrations/v1/connect-events
   ```

   O segredo aparece uma vez e vai direto para o `backend/.env` do Financeiro, junto com o feed:

   ```
   CONNECT_WEBHOOK_SECRET=<o segredo>
   CONNECT_FEED_SECONDS=300
   ```

   Suba a API do Financeiro de novo (`docker compose -f docker-compose.yml -f docker-compose.connect.yml up -d api`).
3. **Webhook:** lance entrevistas ou um adiantamento nas telas do Connect. Em segundos o lançamento muda na Conferência do Connect (e, se já aprovado, o que mudou volta a esperar lá), e o log da API mostra `POST /integrations/v1/connect-events` com 204.
4. **Feed:** rode `create_service_client.py webhook-disable --client-id financeiro-local` e lance de novo. Em até 5 minutos a conta muda (ou na hora, reiniciando a API, que lê o feed ao subir). Depois, `webhook-set` de novo, com a mesma URL: o segredo continua o mesmo.
5. **Conferência diária:** roda na subida da API e uma vez por dia. Quando acha diferença entre o espelho e o Connect, aparece uma linha em **Divergências** ("Conferência de dd/mm/aaaa: ...") e o log diz "Conferência diária com o Connect: N de M projetos com diferença".
6. **Assinatura na mão** (sem o Connect), com o mesmo segredo do `backend/.env`:

   ```bash
   TS=$(date +%s)
   BODY='{"eventId":"00000000-0000-4000-8000-000000000001","seq":1,"type":"project.changed","version":1,"occurredAt":"2026-12-03T15:30:00Z","data":{"projectId":12,"fields":["title"]}}'
   SIG=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$CONNECT_WEBHOOK_SECRET" -hex | sed 's/^.* //')
   curl -i http://localhost:8010/integrations/v1/connect-events -H "Content-Type: application/json"      -H "X-Timestamp: $TS" -H "X-Signature: sha256=$SIG" -d "$BODY"
   ```

   Responde 204; repetir dá 204 de novo, sem guardar outra vez. Com outro segredo, 401 "Assinatura inválida".

## Voltar ao normal

- Rode `webhook-disable` no Connect, tire as linhas `CONNECT_*` do `backend/.env` e suba de novo com `docker compose up -d api`, sem o `-f docker-compose.connect.yml`.
- Os projetos que vieram do Connect ficam no banco local. Para voltar ao banco de antes, restaure a cópia feita antes do teste: `pg_restore` do `backups/local-antes-do-connect-<data>.dump`.
