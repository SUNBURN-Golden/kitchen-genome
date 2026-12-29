# Shared by the scheduled and manual collection entry points.
# Only cron wrappers translate the deployed DeepSeek pin. Direct callers
# retain their explicit KG_AI_ORDER, including a single DeepSeek route.
configure_collection_cron() {
  export KG_EXTRACT_AI="${KG_EXTRACT_AI:-auto}"
  local order="${KG_AI_ORDER:-astra}"
  if [[ "${order,,}" == deepseek && "$KG_EXTRACT_AI" == auto ]]; then
    order=astra
  fi
  export KG_AI_ORDER="${KG_CRON_AI_ORDER:-$order}"

  # An Astra-only job has no reason to source a shared credentials file.
  order=${KG_AI_ORDER//[[:space:]]/}
  if [[ "$KG_EXTRACT_AI" == deepseek || ( "$KG_EXTRACT_AI" == auto && ",${order,,}," == *,deepseek,* ) ]]; then
    if [[ -z ${DEEPSEEK_API_KEY:-} && -f "$HOME/.config/pitchboard/env" ]]; then
      . "$HOME/.config/pitchboard/env" >/dev/null 2>&1 || true
    fi
  fi
}

# Keep delivery and deterministic work running, but never convert an outage
# into an intentional rules-only run. Parse only fixed summary fields.
record_ai_reason() {
  local token reason
  local -a fields
  read -ra fields <<< "$1"
  for token in "${fields[@]}"; do
    case "$token" in reason=*|ai_reason=*|stopped=*) reason="${token#*=}";; *) continue;; esac
    reason="${reason#identical_failures:}"
    case "$reason" in
      quota_exhausted|rate_limited|auth_failed|codex_unavailable|transport_unknown|provider_failed|model_unavailable|invalid_response_or_usage|missing_key)
        if [[ ${KG_AI_DEFERRED:-0} != 1 ]]; then AI_REASON="$reason"; fi
        export KG_AI_DEFERRED=1;;
      balance_low|balance_unavailable)
        # Only the explicitly selected legacy route has a balance gate.
        case "${AI_REASON:-none}" in none|missing_summary|invalid_summary|balance_unavailable) AI_REASON="$reason";; esac;;
      missing_summary|invalid_summary) [[ ${AI_REASON:-none} != none ]] || AI_REASON="$reason";;
    esac
  done
}

collection_ai_args() {
  AI_ARGS=()
  if [[ ${KG_AI_DEFERRED:-0} == 1 ]]; then
    AI_ARGS=(--defer-ai)
  elif [[ ${KG_DEEPSEEK:-1} == 1 && ${KG_EXTRACT_AI:-auto} != none ]]; then
    AI_ARGS=(--ai)
  fi
}
