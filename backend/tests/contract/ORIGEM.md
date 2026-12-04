# Contrato com o P+ Connect (`v1`)

Cópia dos exemplos JSON que o Connect publica em `contract/v1/` (repositório `pesquisemaisbrasil/Entrevistadores-Connect`, branch `develop`). O texto do contrato é o `docs/integracao/contrato-api.md` de lá. Os dois lados validam os mesmos arquivos: aqui, `backend/tests/test_contract_v1.py` com os modelos de `backend/schemas/connect_contract.py`.

| Campo | Valor |
|---|---|
| Commit do Connect | `939a6edfb37cd74162bc8ad3404bf07f75add703` (merge do PR #202, `develop`) |
| Copiado em | 04/12/2026 |
| Arquivos | 56: 26 de rotas (com o feed), 20 erros e 10 eventos |
| Desde a cópia anterior (`d34911ab`) | folha do projeto com e sem chave Pix (`cb13b037`, `86e755bb`), detalhe do projeto com linhas de pagamento e equipe (`b1a0bd77`), `company` tirado do projeto (`fa6a2943`, PR #197) e `team` no `project.changed` |

**Mudou no Connect:** rode `bash scripts/atualizar-contrato-connect.sh`, confira o diff, ajuste os modelos até o teste do contrato passar e atualize esta tabela. É cópia, não submódulo: o repositório do Connect é privado e o CI não teria acesso (ADR 0031).
