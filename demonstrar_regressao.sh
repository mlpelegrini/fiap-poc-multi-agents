#!/usr/bin/env bash
# Demonstra o agent gate barrando uma regressão: cria uma branch a partir da main com uma piora deliberada no
# agente (agente/regressao.py), abre um PR e mostra o check "Agent gate" reprovando. A branch protection da
# main exige esse check, então o PR fica bloqueado para merge.
#
#   ./demonstrar_regressao.sh            # cria a branch, faz push e abre o PR (precisa do gh autenticado)
#   ./demonstrar_regressao.sh --limpar   # fecha o PR e apaga a branch da demonstração
#
# Custo: uma execução da amostra do gate (≈ 50 casos) no provedor de produção.
set -euo pipefail

BRANCH="demo/regressao-agent-gate"
cd "$(dirname "$0")"

if [ "${1:-}" = "--limpar" ]; then
  gh pr close "$BRANCH" --delete-branch --comment "Demonstração encerrada." || true
  git branch -D "$BRANCH" 2>/dev/null || true
  exit 0
fi

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Há mudanças não commitadas; faça commit ou stash antes." >&2
  exit 1
fi

origem=$(git rev-parse --abbrev-ref HEAD)
git fetch origin main
git switch -C "$BRANCH" origin/main
python agente/regressao.py
git commit -am "Demonstração: reduz escaladas para atendimento humano (regressão deliberada)"
git push -f -u origin "$BRANCH"
gh pr create --base main --head "$BRANCH" --label demonstracao \
  --title "Demonstração do agent gate: menos escaladas para humano" \
  --body "PR de demonstração (não mergear). A mudança reduz a fila humana e a média quase não muda, mas fraude_vendedor e falsificado deixam de ser escalados. O check **Agent gate** deve reprovar e a branch protection bloquear o merge. Gerado por \`demonstrar_regressao.sh\`." \
  || gh pr view "$BRANCH" --json url --jq .url
git switch "$origem"

echo
echo "Acompanhe o check (a amostra leva alguns minutos):"
echo "  gh pr checks $BRANCH --watch"
