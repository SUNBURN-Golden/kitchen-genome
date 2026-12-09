#!/usr/bin/env bash
# System-cron entry for the 07:00 KST daily pipeline (independent of any Grok Bot routine).
#   daily_pipeline_cron.sh scheduled   # 07:00: start the daily pipeline in the background (nohup)
#   daily_pipeline_cron.sh catchup     # every 15 min from 09:00: if today's pipeline has not succeeded yet and
#                                      # none is running, start it once (one catch-up per day)
# scripts/daily_pipeline.sh holds its own lock (kg_daily.lock), so overlapping starts exit RESULT=SKIPPED.
set -uo pipefail
KG_HOME="${KG_HOME:-/workspace/kitchen-genome}"
cd "$KG_HOME" || exit 1
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"
# cron has no DEEPSEEK_API_KEY; load it from the cron env file used by scripts/devpipe (never echoed).
[ -n "${DEEPSEEK_API_KEY:-}" ] || { [ -f "$HOME/.config/pitchboard/env" ] && . "$HOME/.config/pitchboard/env"; }
mode="${1:-scheduled}"
DAY=$(TZ=Asia/Seoul date +%Y%m%d)
LOG="$KG_HOME/data_store/logs/daily_pipeline_cron_$DAY.log"
STAMP_DIR="$KG_HOME/data_store/daily_catchup"; mkdir -p "$STAMP_DIR" "$KG_HOME/data_store/logs"

succeeded_today() {
  local f
  for f in "$KG_HOME"/data_store/logs/daily_pipeline_"$DAY".log "$LOG"; do
    [ -f "$f" ] && grep -qE '^RESULT=(DEPLOYED|NO_CHANGE|MERGED_NO_DEPLOY)\b' "$f" && return 0
  done
  return 1
}

if [ "$mode" = catchup ]; then
  [ "$(TZ=Asia/Seoul date +%H)" -ge 9 ] || exit 0
  succeeded_today && exit 0
  [ -e "$STAMP_DIR/$DAY" ] && exit 0
  # still running from 07:00? the pipeline lock is held -> do nothing, do not spend the catch-up
  GIT_COMMON=$(git -C "$KG_HOME" rev-parse --git-common-dir 2>/dev/null || echo .git)
  case "$GIT_COMMON" in /*) ;; *) GIT_COMMON="$KG_HOME/$GIT_COMMON" ;; esac
  if [ -e "$GIT_COMMON/kg_daily.lock" ] && ! flock -n "$GIT_COMMON/kg_daily.lock" true; then exit 0; fi
  date -Is > "$STAMP_DIR/$DAY"
  echo "[$(date -Is)] DAILY_CRON=catchup start" >> "$LOG"
else
  echo "[$(date -Is)] DAILY_CRON=scheduled start" >> "$LOG"
fi
# AI order: Qwen -> DeepSeek -> Codex (준태님 2026-12-09 t181u); KG_AI_ORDER overrides.
KG_EXTRACT_AI="${KG_EXTRACT_AI:-auto}" KG_DEEPSEEK=1 KG_COLLECT=1 KG_IG=1 nohup bash "$KG_HOME/scripts/daily_pipeline.sh" "$KG_HOME" >> "$LOG" 2>&1 < /dev/null &
exit 0
