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

   Ela mostra os escopos, os projetos (quantos com empresa), itens a pagar, adiantamentos, saldo, orçamento, situação fiscal e o feed.
2. **Ligar as empresas:** em Cadastros → Empresas, em cada empresa, escolha a **Empresa no P+ Connect** (Pesquise+ ou IHEA).
3. **Ver os projetos:**
   - Em Cadastros → Projetos, **Atualizar do Connect** traz os projetos com empresa ligada. O aviso diz o que ficou de fora e por quê.
   - A busca a cada 30 s (`CONNECT_PROJECTS_SYNC_SECONDS`) traz sozinha o projeto que você criar ou editar nas telas do Connect.
   - Projeto antigo do Connect, sem empresa, fica só no espelho dos comprovantes.
4. **Ver a folha em Contas a pagar** (03/12): com `CONNECT_PAYROLL_ENABLED=true` e com **unidade** e **centro de custo** preenchidos no projeto em Cadastros, a mesma busca de 30 s traz as entrevistas a pagar do projeto como um lançamento **Do Connect** por data de pagamento. É preciso ter ativos o plano de contas **006.047** e a forma de pagamento **PIX**; sem eles, o log da API diz "Folha do Connect parada". Só entra o que o Connect lançou a partir de `CONNECT_PAYROLL_FROM`; vazia, a folha não roda. O histórico da conta mostra o que a folha fez, com "P+ Connect" como autor.

## Voltar ao normal

- Tire as linhas `CONNECT_*` do `backend/.env` e suba de novo com `docker compose up -d api`, sem o `-f docker-compose.connect.yml`.
- Os projetos que vieram do Connect ficam no banco local. Para voltar ao banco de antes, restaure a cópia feita antes do teste: `pg_restore` do `backups/local-antes-do-connect-<data>.dump`.
