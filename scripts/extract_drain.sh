#!/usr/bin/env bash
# Run in the gaps documented in docs/data/EXTRACT_DRAIN_DESIGN.md (Asia/Seoul).
# KG_EXTRACT_AI: auto (default DeepSeek, override with KG_CRON_AI_ORDER),
# codex (logged-in codex CLI, gpt-6.2-sol high, parallel turns),
# deepseek (old behaviour: DeepSeek primary, one backup from config/ai_providers.json), or none (rules only).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/collection_ai.sh"
configure_collection_cron
export KG_HOME="${KG_HOME:-/workspace/kitchen-genome}"
cd "$KG_HOME"
export PYTHONPATH=daemon
# cron PATH is /usr/bin:/bin; the Codex launcher lives in ~/.local/bin.
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"
DB="${KG_SERVICE_DB:-$KG_HOME/data_store/kg_service.db}"
AI_ARGS=()
case "$KG_EXTRACT_AI" in
  codex) AI_ARGS=(--codex) ;;
  none) ;;
  *) [ "${KG_DEEPSEEK:-1}" != 1 ] || AI_ARGS=(--ai) ;;
esac
if [ "${KG_AI_REVIEW:-1}" = 1 ] && [ "${#AI_ARGS[@]}" -gt 0 ]; then
  AI_ARGS+=(--review-first)
fi
if [ "${1:-}" = "--until-empty" ]; then
  exec python3 -m kg_collect --db "$DB" extract-drain --until-empty "${AI_ARGS[@]}"
fi
UNTIL=$(TZ=Asia/Seoul date +%H:50)
exec python3 -m kg_collect --db "$DB" extract-drain --until "$UNTIL" "${AI_ARGS[@]}"
