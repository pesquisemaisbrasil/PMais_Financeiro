#!/usr/bin/env bash
# Baixa de novo os exemplos do contrato do P+ Connect (contract/v1/, branch develop) para
# backend/tests/contract/v1/ e mostra o que mudou (ADR 0031). Precisa do `gh` com acesso ao
# repositório do Connect. Depois: ajuste backend/schemas/connect_contract.py até o
# backend/tests/test_contract_v1.py passar e atualize o commit em backend/tests/contract/ORIGEM.md.
#
#   bash scripts/atualizar-contrato-connect.sh [branch]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO="pesquisemaisbrasil/Entrevistadores-Connect"
BRANCH="${1:-develop}"
DEST="$ROOT/backend/tests/contract/v1"

command -v gh >/dev/null || { echo "Falta o gh (GitHub CLI) com acesso ao $REPO"; exit 1; }
SHA=$(gh api "repos/$REPO/commits/$BRANCH" --jq .sha)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

for path in $(gh api "repos/$REPO/git/trees/$SHA?recursive=1" \
  --jq '.tree[] | select(.type=="blob") | select(.path | startswith("contract/v1/")) | .path'); do
  rel="${path#contract/v1/}"
  mkdir -p "$TMP/$(dirname "$rel")"
  gh api -H "Accept: application/vnd.github.raw" "repos/$REPO/contents/$path?ref=$SHA" > "$TMP/$rel"
done

rm -rf "$DEST"
mkdir -p "$DEST"
cp -R "$TMP/." "$DEST/"
echo "Contrato do Connect em $SHA ($BRANCH): $(find "$DEST" -name '*.json' | wc -l | tr -d ' ') arquivos"
git -C "$ROOT" status --short -- backend/tests/contract
echo "Atualize o commit em backend/tests/contract/ORIGEM.md e rode: pytest tests/test_contract_v1.py"
