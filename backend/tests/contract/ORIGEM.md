# Contrato com o P+ Connect (`v1`)

Cópia dos exemplos JSON que o Connect publica em `contract/v1/` (repositório `pesquisemaisbrasil/Entrevistadores-Connect`, branch `develop`). O texto do contrato é o `docs/integracao/contrato-api.md` de lá. Os dois lados validam os mesmos arquivos: aqui, `backend/tests/test_contract_v1.py` com os modelos de `backend/schemas/connect_contract.py`.

| Campo | Valor |
|---|---|
| Commit do Connect | `d34911ab8a0d00c333178f48e46d19f621c62e45` (merge do PR #193, `feat/integracao-devolucao`) |
| Copiado em | 01/12/2026 |
| Arquivos | 51: 21 de rotas (com o feed), 20 erros e 10 eventos |
| Ajuste à mão | 04/12/2026: `company` tirado de `projects.get.response.200.json` e de `project.changed`, como no commit `fa6a2943` do Connect (PR #197, empresa que fatura removida). As rotas novas de lá (detalhe do projeto, planilha de pagamento) ainda não foram copiadas |

**Mudou no Connect:** rode `bash scripts/atualizar-contrato-connect.sh`, confira o diff, ajuste os modelos até o teste do contrato passar e atualize esta tabela. É cópia, não submódulo: o repositório do Connect é privado e o CI não teria acesso (ADR 0031).
