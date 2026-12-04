#!/usr/bin/env bash
# Kitchen Genome daily pipeline: crawl -> apply -> build -> PR/squash-merge -> deploy prep.
# Headless up to the Cloudflare deploy; the deploy itself needs the user-Cloudflare connector (see README "자동 크롤러").
# Usage: bash scripts/daily_pipeline.sh [/path/to/clone]   (default KG_DAILY_REPO or /tmp/kg; falls back to /workspace/kitchen-genome when that path is gone,
# e.g. /tmp/kg symlink lost after a box restore — the 2026-11-03 07:00 run died on `cd /tmp/kg`)
# Runs take ~13+ minutes: callers with a hard time limit should background the pipeline and wait for its RESULT line in the log.
# Exit 0 always on success; last line is one of: RESULT=NO_CHANGE | RESULT=MERGED_NO_DEPLOY pr=<url> | RESULT=NEEDS_DEPLOY pr=<url> | RESULT=DEPLOYED pr=<url>
# Collection is in-place and never calls the legacy Instagram account. AI findings never apply through the rule path;
# the DeepSeek review stage (daemon/kg_ai/review.py) reviews each one: approved -> seed `ai_reviewed` (badged 'AI 검토',
# source URL, data/ai_review_log.jsonl for rollback), rejected -> closed with reason.
set -euo pipefail
REPO="${1:-${KG_DAILY_REPO:-/tmp/kg}}"; KG_HOME="${KG_HOME:-/workspace/kitchen-genome}"
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
CF_TOKEN="${KG_CF_TOKEN_FILE:-/home/box/.secrets/cloudflare_pages_token}"
STAGE=resolve; FINAL=0; AI_REASON=none
DAY=$(date +%Y%m%d); BR="crawl/$DAY"
CRAWL_CREATED=0; PR_SUCCEEDED=0; BASE_SHA=
mkdir -p "$KG_HOME/data_store/logs"
exec 3>&1
# Keep logging even if the caller closes its output pipe during a timeout.
exec > >(trap '' HUP INT TERM; exec tee -ap "$KG_HOME/data_store/logs/daily_pipeline_$DAY.log" 3>&-) 2>&1
LOG_PID=$!
# Instagram is on by default. Set KG_INSTAGRAM_ENABLED=0 to skip the IG step.
export KG_INSTAGRAM_ENABLED="${KG_INSTAGRAM_ENABLED:-1}"
if [ "$KG_INSTAGRAM_ENABLED" != 1 ]; then
  export KG_IG=0
else
  export KG_IG="${KG_IG:-1}"
fi
record_ai_reason() {
  local line="$1" reason=none token
  for token in $line; do
    case "$token" in reason=*|ai_reason=*) reason="${token#*=}";; esac
  done
  case "$reason" in
    balance_low) AI_REASON=balance_low;;
    balance_unavailable) [ "$AI_REASON" = balance_low ] || AI_REASON=balance_unavailable;;
    missing_summary|invalid_summary) [ "$AI_REASON" != none ] || AI_REASON="$reason";;
  esac
}
finish() {
  local rc=$?
  trap '' HUP INT TERM
  if [ "$rc" != 0 ] && [ "$CRAWL_CREATED" = 1 ] && [ "$PR_SUCCEEDED" = 0 ]; then
    {
      git checkout -q -- sources || true
      if [ "$(git symbolic-ref -q --short HEAD)" = "$BR" ] && [ "$(git rev-parse HEAD)" = "$BASE_SHA" ]; then
        # A review-stage failure can replay delivery from SQLite on the next crawl.
        case "$STAGE" in
          ai_review_backlog|ai_review)
            git restore --source="$BASE_SHA" --staged --worktree -- data/seed.json data/ai_review_log.jsonl || true;;
        esac
        to_main; git branch -D "$BR" || true
      fi
    } >/dev/null 2>&1 || true
  fi
  if [ "$FINAL" = 0 ]; then
    echo "RESULT=FAILED stage=$STAGE reason=command_failed exit=$rc ai_reason=$AI_REASON"
  fi
  # Close the tee pipe and drain it before returning so the RESULT is on disk.
  exec 1>&3 2>&3 3>&-
  wait "$LOG_PID" || true
  return "$rc"
}
on_signal() {
  trap '' HUP INT TERM
  FINAL=1
  echo "RESULT=FAILED stage=$STAGE reason=signal_$1 ai_reason=$AI_REASON"
  exit "$((128 + $2))"
}
# Move to up-to-date main. `git checkout main` fails when another worktree (e.g. /workspace/kitchen-genome)
# already has main checked out; on 2026-11-20 that failure was ignored and crawl/20261120 was cut from a stale
# branch, so PR #115 conflicted with main. Fall back to a detached origin/main; callers treat failure as fatal.
to_main() {
  { git checkout -q main 2>/dev/null && git pull -q --ff-only; } || { git fetch -q origin main && git checkout -q --detach FETCH_HEAD; }
}
trap finish EXIT
trap 'on_signal HUP 1' HUP
trap 'on_signal INT 2' INT
trap 'on_signal TERM 15' TERM
if [ ! -d "$REPO/.git" ] && [ ! -f "$REPO/.git" ]; then
  if [ -d "$KG_HOME/.git" ]; then echo "WARN: $REPO is not a clone; using $KG_HOME"; REPO="$KG_HOME"
  else echo "FATAL: no clone at $REPO or $KG_HOME"; exit 2; fi
fi
[ "${KG_RESOLVE_ONLY:-0}" = 1 ] && { echo "REPO=$REPO"; FINAL=1; exit 0; }
cd "$REPO"
REPO=$PWD
STAGE=git
GIT_COMMON=$(git rev-parse --git-common-dir)
exec 9>"$GIT_COMMON/kg_daily.lock"
if ! flock -n 9; then FINAL=1; echo 'RESULT=SKIPPED reason=locked'; exit 0; fi
export KG_DAILY_LOCK_FD=9
export KG_WEB_RUN_ID="daily_${DAY}_$$_$(date +%s)"
if ! git diff --quiet || ! git diff --cached --quiet; then echo 'FATAL: tracked changes present'; exit 2; fi
to_main || { echo "FATAL: cannot check out origin/main"; exit 2; }
KG_DB="${KG_SERVICE_DB:-$KG_HOME/data_store/kg_service.db}"
export KG_SERVICE_DB="$KG_DB" KG_HOME
acknowledge_review() {
  if [ -f "$KG_DB" ]; then
    PYTHONPATH=daemon timeout 30 python3 -m kg_ai --db "$KG_DB" --seed "$REPO/data/seed.json" --acknowledge-merged 2>/dev/null \
      || echo 'AI_REVIEW_ACK=deferred'
  fi
}
acknowledge_review
BASE_SHA=$(git rev-parse HEAD)
git branch -d "$BR" >/dev/null 2>&1 || true; git checkout -q -b "$BR"
CRAWL_CREATED=1
# Another process sharing this working tree (e.g. a dev/review-fix session) can switch branches mid-run;
# on 2026-11-12 07:33 that put the crawl commit on feat/ai-entertainment-prefilter and the PR stage failed
# with "No commits between main and crawl/…". Refuse to commit or push unless HEAD is still our branch.
assert_branch() {
  local cur; cur=$(git symbolic-ref -q --short HEAD || echo DETACHED)
  if [ "$cur" != "$BR" ] || ! git merge-base --is-ancestor "$BASE_SHA" HEAD; then
    FINAL=1; echo "RESULT=FAILED stage=$STAGE reason=branch_switched head=$cur expected=$BR ai_reason=$AI_REASON"; exit 4
  fi
}
ai_review() {
  if [ -f "$KG_DB" ]; then
    local budget="$1" margin="$2" workers="$3" out rc=0
    local args=(--managed --workers "$workers")
    if [[ ! "$budget" =~ ^[1-9][0-9]*$ ]]; then
      echo 'AI_REVIEW failed reason=invalid_budget'
      return 2
    fi
    if [ "${KG_DEEPSEEK:-1}" != 1 ] || [ "${KG_AI_REVIEW:-1}" != 1 ]; then
      args+=(--delivery-only)
    fi
    out=$(KG_AI_REVIEW_BUDGET_SEC="$budget" PYTHONPATH=daemon timeout -k 10 "$((budget + margin))" \
      python3 -m kg_ai --db "$KG_DB" --seed "$REPO/data/seed.json" --log "$REPO/data/ai_review_log.jsonl" "${args[@]}" 2>/dev/null) \
      || rc=$?
    if [ "$rc" != 0 ]; then
      printf '%s\n' "$out" | sed -n '/^AI_REVIEW /p'
      echo "AI_REVIEW failed exit=$rc"
      return "$rc"
    fi
    out=$(printf '%s\n' "$out" | sed -n '/^AI_REVIEW/p' | tail -1)
    [ -n "$out" ] || out='AI_REVIEW skipped reason=missing_summary'
    printf '%s\n' "$out"
    record_ai_reason "$out"
  fi
}
STAGE=ai_review_backlog
ai_review "${KG_AI_REVIEW_BACKLOG_BUDGET_SEC:-1800}" 300 8
STAGE=crawl
python3 crawler/crawl.py
# Web collection does not wait on Instagram. The legacy account is not invoked.
STAGE=collect
COLLECT_LOG=$(bash "$SCRIPT_DIR/collect_daily.sh" "$REPO" || true)
printf '%s\n' "$COLLECT_LOG"  # includes the closed-day COLLECT_METRICS line
COLLECT_OUT=$(printf '%s\n' "$COLLECT_LOG" | sed -n '/^COLLECT=/p' | tail -1)
IG_OUT=$(printf '%s\n' "$COLLECT_LOG" | sed -n '/^IG_/p' | tail -1)
[ -n "$COLLECT_OUT" ] || COLLECT_OUT='COLLECT=failed reason=missing_summary'
[ -n "$IG_OUT" ] || IG_OUT='IG_FAILED account=kitchen.genome reason=missing_summary'
echo "$IG_OUT"
record_ai_reason "$COLLECT_OUT"
# Machine registry edits ship separately through human-reviewed PRs.
git checkout -q -- sources 2>/dev/null || true
STAGE=daemon
AI_ARGS=()
[ "${KG_DEEPSEEK:-1}" != 1 ] || AI_ARGS=(--deepseek)
if [ "${KG_COLLECT:-1}" = 1 ] && [ -f "$KG_DB" ]; then
  DAEMON_RC=0
  DAEMON_JSON=$(mktemp)
  PYTHONPATH=daemon timeout 600 python3 -m kg_daemon --db "$KG_DB" run --collect-db "$KG_DB" \
    "${AI_ARGS[@]}" >"$DAEMON_JSON" 2>/dev/null || DAEMON_RC=$?
  if [ ! -s "$DAEMON_JSON" ]; then
    DAEMON_OUT="DAEMON=finished exit=$DAEMON_RC reason=missing_summary"
  else
    DAEMON_OUT=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); s=d.get("ai_stats") or {}; print("DAEMON=finished exit="+sys.argv[2], "ai="+d.get("ai","disabled"), "reason="+d.get("ai_reason","none"), "ai_skipped_no_targets="+str(s.get("skipped_no_targets",0)), "ai_skipped_balance="+str(s.get("skipped_balance",0)))' "$DAEMON_JSON" "$DAEMON_RC" 2>/dev/null) || DAEMON_OUT="DAEMON=finished exit=$DAEMON_RC reason=invalid_summary"
  fi
  rm -f "$DAEMON_JSON"
  echo "$DAEMON_OUT"
  record_ai_reason "$DAEMON_OUT"
fi
STAGE=ai_review
ai_review "${KG_AI_REVIEW_BUDGET_SEC:-480}" 120 1
STAGE=digest
python3 scripts/build_weekly_digest.py --repo "$REPO"
STAGE=apply
python3 crawler/apply.py
python3 data/enrich_en.py
STAGE=build
python3 scripts/build_deploy.py >/dev/null
# guards: verdicts and newsletter stay hidden, no noindex anywhere
grep -q '^const SHOW_VERDICTS=false;' web/app.js
grep -q '^const SHOW_NEWSLETTER=false;' web/app.js
if grep -rqi 'noindex' web; then echo "GUARD FAIL: noindex found"; exit 3; fi
STAGE=pr
assert_branch
git add -A data crawler web scripts .gitignore
if git diff --cached --quiet; then to_main; acknowledge_review; git branch -D "$BR" -q; echo "$IG_OUT"; FINAL=1; echo "RESULT=NO_CHANGE reason=$AI_REASON"; exit 0; fi
WEB_CHANGED=0; git diff --cached --quiet -- web || WEB_CHANGED=1
SUM=$(python3 -c "import json;s=json.load(open('crawler/out/last_summary.json'));p=s.get('publication',{});v=p.get('new_alumni_verified',0);c=p.get('new_alumni_checking',0);u=p.get('upgraded',0);a=[f\"{r['name']}: {r['kind']} {r.get('new_name') or r.get('field') or ''}\" for r in s['applied'] if r['kind'] not in ('new_alumni','upgrade_alumni')];a+=([f'new_alumni {v} verified, {c} checking'] if v+c else [])+([f'{u} alumni upgraded'] if u else []);print('; '.join(a) or 'pending queue only','| pending',s['pending_count'])")
git commit -q -m "crawl $DAY: $SUM"
assert_branch
[ "$(git rev-list --count "$BASE_SHA"..HEAD)" = 1 ] || { FINAL=1; echo "RESULT=FAILED stage=pr reason=unexpected_commits expected=$BR ai_reason=$AI_REASON"; exit 4; }
git push -q -u origin "$BR" --force
PR=$(gh pr create --repo SUNBURN-Golden/kitchen-genome --base main --head "$BR" --title "crawl $DAY: $SUM" \
  --body "Automated daily crawl (scripts/daily_pipeline.sh). $SUM. See crawler/applied.json for source audit and crawler/pending.json for crawler review. New alumni with corroborated sources are verified. Source-attributed single-source alumni show 확인 중. Independent corroboration upgrades the existing entry. Rollback: scripts/site_publication_rollback.py. AI-reviewed quotes are badged AI 검토 and logged in data/ai_review_log.jsonl. Quote rollback: scripts/ai_review_rollback.py. Site guards passed.")
gh pr merge "$PR" --squash --delete-branch
PR_SUCCEEDED=1
to_main
acknowledge_review
python3 scripts/build_deploy.py >/dev/null   # dist/deploy_kitchengenome.js from merged main
echo "$IG_OUT"
FINAL=1
if [ "$WEB_CHANGED" = 1 ]; then
  if [ -f "$CF_TOKEN" ]; then
    ./deploy.sh main >/dev/null && echo "RESULT=DEPLOYED pr=$PR reason=$AI_REASON" || echo "RESULT=NEEDS_DEPLOY pr=$PR reason=$AI_REASON"
  else
    echo "RESULT=NEEDS_DEPLOY pr=$PR reason=$AI_REASON"
  fi
else
  echo "RESULT=MERGED_NO_DEPLOY pr=$PR reason=$AI_REASON"
fi
