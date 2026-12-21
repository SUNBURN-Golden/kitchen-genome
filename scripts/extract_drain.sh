#!/usr/bin/env bash
# Run in the gaps documented in docs/data/EXTRACT_DRAIN_DESIGN.md (Asia/Seoul).
# KG_EXTRACT_AI: auto (default; ordered chain Qwen -> DeepSeek -> Codex, override with KG_AI_ORDER),
# codex (logged-in codex CLI, gpt-6.2-sol high, parallel turns),
# deepseek (old behaviour: DeepSeek primary, one backup from config/ai_providers.json), or none (rules only).
export KG_EXTRACT_AI="${KG_EXTRACT_AI:-auto}"
set -euo pipefail
export KG_HOME="${KG_HOME:-/workspace/kitchen-genome}"
cd "$KG_HOME"
export PYTHONPATH=daemon
# cron PATH is /usr/bin:/bin; the codex CLI lives in ~/.local/bin and needs node from /usr/local/bin.
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"
# Cron may lack the exported key. Keep running if the file is absent.
if [[ -z ${DEEPSEEK_API_KEY:-} && -f "$HOME/.config/pitchboard/env" ]]; then
  . "$HOME/.config/pitchboard/env" >/dev/null 2>&1 || true
fi
DB="${KG_SERVICE_DB:-$KG_HOME/data_store/kg_service.db}"
AI_ARGS=()
case "$KG_EXTRACT_AI" in
  codex) AI_ARGS=(--codex) ;;
  none) ;;
  *) [ "${KG_DEEPSEEK:-1}" != 1 ] || AI_ARGS=(--deepseek) ;;
esac
if [ "${KG_AI_REVIEW:-1}" = 1 ] && [ "${#AI_ARGS[@]}" -gt 0 ]; then
  AI_ARGS+=(--review-first)
fi
if [ "${1:-}" = "--until-empty" ]; then
  exec python3 -m kg_collect --db "$DB" extract-drain --until-empty "${AI_ARGS[@]}"
fi
UNTIL=$(TZ=Asia/Seoul date +%H:50)
exec python3 -m kg_collect --db "$DB" extract-drain --until "$UNTIL" "${AI_ARGS[@]}"
