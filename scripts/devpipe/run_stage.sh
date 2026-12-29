#!/usr/bin/env bash
# Usage: run_stage.sh <stage> <logfile> <prompt>
# Review lanes advance only on quota or availability failures.
set -uo pipefail
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
if [[ -z ${DEEPSEEK_API_KEY:-} && -f "$HOME/.config/pitchboard/env" ]]; then
  . "$HOME/.config/pitchboard/env" >/dev/null 2>&1 || true
fi
stage="$1"; log="$2"; prompt="$3"
review=false
case "$stage" in
  *_review) review=true ;;
esac
mapfile -t lanes < <(python3 -c 'import json,sys;print("\n".join(json.load(open(sys.argv[1]))[sys.argv[2]]))' "$HERE/config/dev_lanes.json" "$stage") || exit 2
: > "$log"
run_one() {
  local kind="${1%%:*}" rest="${1#*:}" model effort
  model="${rest%%:*}"; effort="medium"; [ "$rest" != "$model" ] && effort="${rest#*:}"
  case "$kind" in
    codex)    local -a args=(-m "$model" -c "model_reasoning_effort=\"$effort\"" -)
              if $review; then
                # Validate separately so a rejected prompt never starts Codex.
                printf "%s" "$prompt" | DEEPSEEK_API_KEY="${DEEPSEEK_API_KEY:-}" \
                  ZAI_CODING_PLAN_API_KEY="${ZAI_CODING_PLAN_API_KEY:-}" ZAI_API_KEY="${ZAI_API_KEY:-}" \
                  python3 "$HERE/scripts/devpipe/review_prompt.py" || return $?
                printf "%s" "$prompt" | env -u DEEPSEEK_API_KEY -u ZAI_CODING_PLAN_API_KEY -u ZAI_API_KEY \
                  codex exec --sandbox read-only "${args[@]}"
              else
                printf "%s\n" "$prompt" | codex exec --dangerously-bypass-approvals-and-sandbox "${args[@]}"
              fi ;;
    agy)      local out rc; out="$(env -u DEEPSEEK_API_KEY -u ZAI_CODING_PLAN_API_KEY -u ZAI_API_KEY agy -p "$prompt" --model "$model" --effort "$effort" --print-timeout 0 2>&1)"; rc=$?
              if [[ -n ${DEEPSEEK_API_KEY:-} ]]; then out=${out//"$DEEPSEEK_API_KEY"/***}; fi
              if [[ -n ${ZAI_CODING_PLAN_API_KEY:-} ]]; then out=${out//"$ZAI_CODING_PLAN_API_KEY"/***}; fi
              if [[ -n ${ZAI_API_KEY:-} ]]; then out=${out//"$ZAI_API_KEY"/***}; fi
              printf "%s\n" "$out"
              if (( rc != 0 )); then
                local status_prefix='\b(http(/[0-9.]+)?|status([_-]?code)?|code|error)[[:space:]"=:_-]*'
                grep -qiE "quota|rate.?limit|resource.?exhausted|\b429\b|${status_prefix}429\b" <<< "$out" && return 75
                grep -qiE "${status_prefix}5([0-9]{2}|xx)\b|unavailable|overloaded|bad gateway|internal[ _-](server[ _-])?error|connection (refused|reset)|(^|[^[:alnum:]_-])timeout\b|timed out|ECONN(REFUSED|RESET)" <<< "$out" && return 76
                # Reserve 75 and 76 for classified failures only.
                if (( rc == 75 || rc == 76 )); then return 1; fi
              fi
              return "$rc" ;;
    deepseek) if $review; then
                printf "%s" "$prompt" | KG_DEV_REVIEW_PROVIDER=deepseek DEEPSEEK_API_KEY="${DEEPSEEK_API_KEY:-}" python3 "$HERE/scripts/devpipe/deepseek_review.py"
                return $?
              fi
              [ -n "${DEEPSEEK_API_KEY:-}" ] || { echo "DEEPSEEK_API_KEY not set"; return 77; }
              mkdir -p "$HOME/.claude-deepseek"
              printf "%s\n" "$prompt" | env -u CLAUDE_CONFIG_DIR CLAUDE_CONFIG_DIR="$HOME/.claude-deepseek" \
                ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic ANTHROPIC_AUTH_TOKEN="$DEEPSEEK_API_KEY" \
                ANTHROPIC_MODEL="$model" ANTHROPIC_SMALL_FAST_MODEL="$model" ANTHROPIC_DEFAULT_HAIKU_MODEL="$model" API_TIMEOUT_MS=600000 \
                claude -p --dangerously-skip-permissions --model "$model" ;;
    glm)      if $review; then
                printf "%s" "$prompt" | KG_DEV_REVIEW_PROVIDER=glm ZAI_CODING_PLAN_API_KEY="${ZAI_CODING_PLAN_API_KEY:-}" ZAI_API_KEY="${ZAI_API_KEY:-}" GLM_REVIEW_MODEL="$model" python3 "$HERE/scripts/devpipe/glm_review.py"
                return $?
              fi
              printf "%s\n" "$prompt" | env -u CLAUDE_CONFIG_DIR claude -p --dangerously-skip-permissions --effort xhigh ;;
    qwen)     ( source /workspace/qwen_env.sh && printf "%s\n" "$prompt" | claude -p --dangerously-skip-permissions --model "$model" ) ;;
    devin|swe2) local pf; pf="$(mktemp)"; printf "%s\n" "$prompt" > "$pf"
              devin -p --prompt-file "$pf" --model "$model" --permission-mode dangerous --respect-workspace-trust false; local rc=$?; rm -f "$pf"; return $rc ;;
    *) echo "unknown runner $1"; return 2 ;;
  esac
}
# Filter both output streams before writing the log, including on success.
redact_output() {
  DEEPSEEK_API_KEY="${DEEPSEEK_API_KEY:-}" ZAI_CODING_PLAN_API_KEY="${ZAI_CODING_PLAN_API_KEY:-}" ZAI_API_KEY="${ZAI_API_KEY:-}" python3 -c '
import os, pathlib, sys
keys = [
    os.environb.get(b"DEEPSEEK_API_KEY", b"").strip(),
    os.environb.get(b"ZAI_CODING_PLAN_API_KEY", b"").strip(),
    os.environb.get(b"ZAI_API_KEY", b"").strip(),
]
try:
    keys.append(pathlib.Path("/home/box/.qwen/token_plan_key").read_bytes().strip())
except (FileNotFoundError, PermissionError):
    pass
for line in sys.stdin.buffer:
    for key in keys:
        if key:
            line = line.replace(key, b"***")
    sys.stdout.buffer.write(line)
'
}

for lane in "${lanes[@]}"; do
  echo "[$(date -Is)] $stage -> $lane" >> "$log"
  if run_one "$lane" 2>&1 | redact_output >> "$log"; then
    echo "[$(date -Is)] $stage OK via $lane" >> "$log"
    exit 0
  else
    rc=$?
  fi
  if $review && [[ $rc != 75 && $rc != 76 ]]; then
    echo "[failed] $lane stopped (rc=$rc)" >> "$log"
    if [[ $lane == codex:* && $rc == 78 ]]; then exit 78; fi
    break
  fi
  echo "[fallback] $lane failed (rc=$rc)" >> "$log"
done
exit 1
