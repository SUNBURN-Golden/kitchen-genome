#!/usr/bin/env bash
# In-place Kitchen Genome collection. No checkout, commit, merge, or deploy.
# Web collection runs even when Instagram is skipped. Never calls the legacy Instagram account.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/collection_ai.sh"
REPO="${1:-.}"
KG_HOME="${KG_HOME:-/workspace/kitchen-genome}"
KG_DB="${KG_SERVICE_DB:-$KG_HOME/data_store/kg_service.db}"
export KG_SERVICE_DB="$KG_DB"
cd "$REPO"
collection_ai_args
if [ "${KG_COLLECT:-1}" = 1 ] && [ -f "$KG_DB" ]; then
  COLLECT_JSON=$(mktemp)
  COLLECT_RC=0
  KG_COLLECT_TIMEOUT="${KG_COLLECT_TIMEOUT:-1680}" PYTHONPATH=daemon timeout "${KG_COLLECT_TIMEOUT:-1680}" python3 -m kg_collect --db "$KG_DB" cycle \
    --no-browser "${AI_ARGS[@]}" >"$COLLECT_JSON" 2>/dev/null || COLLECT_RC=$?
  if [ "$COLLECT_RC" = 0 ]; then
    COLLECT_OUT=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); s=d.get("ai_stats") or {}; print("COLLECT="+d["status"], "run="+str(d.get("run_id")), "ai="+d.get("ai","disabled"), "reason="+d.get("ai_reason","none"), "cost="+str(d.get("cost_used")), "egress="+str(d.get("egress","unknown")), "egress_reason="+str(d.get("egress_reason","unknown")), "ai_docs=%s/%s/%s/%s/%s" % (s.get("considered",0), s.get("skipped_filter",0), s.get("called",0), s.get("failed",0), s.get("findings",0)), "ai_skipped_no_targets="+str(s.get("skipped_no_targets",0)), "ai_skipped_balance="+str(s.get("skipped_balance",0)), "ai_skipped_unknown_attempt="+str(s.get("skipped_unknown_attempt",0)))' "$COLLECT_JSON") || COLLECT_OUT='COLLECT=failed reason=invalid_summary'
  else
    COLLECT_OUT="COLLECT=failed reason=exit_$COLLECT_RC"
    # A later deterministic stage can fail after the provider refused work.
    # Keep the exit diagnostic and forward only a recognized summary reason.
    if reason=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("ai_reason","none"))' "$COLLECT_JSON" 2>/dev/null); then
      AI_REASON=none
      record_ai_reason "ai_reason=$reason"
      if [[ $AI_REASON != none ]]; then COLLECT_OUT+=" ai_reason=$AI_REASON"; fi
    fi
  fi
  rm -f "$COLLECT_JSON"
else
  COLLECT_OUT='COLLECT=skipped reason=disabled_or_missing_db ai=disabled'
fi
echo "$COLLECT_OUT"
record_ai_reason "$COLLECT_OUT"
# Master switch wins: even KG_IG=1 does not run Instagram unless KG_INSTAGRAM_ENABLED=1 (default on).
if [ "${KG_INSTAGRAM_ENABLED:-1}" != 1 ]; then
  IG_OUT='IG_SKIPPED account=kitchen.genome reason=disabled'
elif [ "${KG_AI_DEFERRED:-0}" = 1 ]; then
  IG_OUT='IG_SKIPPED account=kitchen.genome reason=ai_deferred'
elif [ "${KG_IG:-0}" = 1 ] && [ -f "$KG_DB" ]; then
  IG_RC=0
  IG_OUT=$(PYTHONPATH=daemon timeout --kill-after=15 900 python3 crawler/instagram_kg.py --db "$KG_DB" \
    "${AI_ARGS[@]}" 2>/dev/null) || IG_RC=$?
  if [ "$IG_RC" = 124 ] || [ "$IG_RC" = 137 ]; then
    IG_OUT="IG_FAILED account=kitchen.genome reason=timeout"
  fi
  IG_OUT=$(printf '%s\n' "$IG_OUT" | sed -n '/^IG_\(OK\|SKIPPED\|BLOCKED\|FAILED\) /p' | tail -1)
  if [ -z "$IG_OUT" ]; then
    IG_OUT="IG_FAILED account=kitchen.genome reason=exit_$IG_RC"
  fi
else
  IG_OUT='IG_SKIPPED account=kitchen.genome reason=disabled_or_missing_db'
fi
echo "$IG_OUT"
if [ -f "$KG_DB" ]; then
  PYTHONPATH=daemon timeout 30 python3 -m kg_collect --db "$KG_DB" daily-summary \
    --seed "$PWD/data/seed.json" --heldout "$(dirname "$KG_DB")/gold/gold_heldout_articles.json" \
    --rules "$PWD/tests/fixtures/gold_heldout_v13.json" --dev "$PWD/tests/fixtures/gold_synthetic.json" 2>/dev/null \
    || echo 'COLLECT_METRICS unavailable'
fi
exit 0
