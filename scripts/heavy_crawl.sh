#!/usr/bin/env bash
# Resumable private web collection and eligible article extraction.
# Usage: heavy_crawl.sh <until KST HH:MM> <block-name> [--optional]
#        heavy_crawl.sh catchup      # start the current block only if its scheduled slot was missed (box paused / cron skipped)
# cron (box): 00:00-03:00 and 11:00-14:00 KST, optional 22:00-24:00 (runs when work is due);
#             catch-up tick every 15 min (see scripts/heavy_crawl.crontab). flock + timeout in cron.
# Public web prefers the zecbot tunnel. Confirmed local tunnel failure selects box egress.
# Extraction shares the configured daily AI default and request ledger. KG_IG=0.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/collection_ai.sh" || exit 1
configure_collection_cron
KG_HOME="${KG_HOME:-/workspace/kitchen-genome}"
cd "$KG_HOME" || exit 1
mkdir -p data_store/logs
export PYTHONPATH=daemon
if [ "${1:-}" = "catchup" ]; then
  # Decide before taking the lock so idle ticks stay silent; re-check under the lock below.
  decision=$(python3 -m kg_collect.heavy_catchup "$KG_HOME/data_store/heavy_queue.db" 2>&1) || {
    echo "[$(date -Is)] HEAVY=catchup_error detail=${decision:0:200}"; exit 0; }
  case "$decision" in
    RUN\ *) set -- ${decision#RUN } ;;
    *) exit 0 ;;
  esac
  catchup=1
fi
exec 9>"$KG_HOME/data_store/heavy_crawl.lock"
if ! flock -n 9; then echo "[$(date -Is)] HEAVY=skipped reason=locked block=${2:-?}"; exit 0; fi
if [ "${catchup:-0}" = 1 ]; then
  decision=$(python3 -m kg_collect.heavy_catchup "$KG_HOME/data_store/heavy_queue.db" 2>&1)
  case "$decision" in
    RUN\ *) set -- ${decision#RUN } ;;
    *) exit 0 ;;
  esac
  if [ "${2:-}" = catchup ] && [ -n "${3:-}" ]; then
    # Out-of-window catch-up for a missed period: one attempt per missed slot (stamp written before starting).
    stamp_dir="$KG_HOME/data_store/heavy_catchup"; mkdir -p "$stamp_dir"
    if [ -e "$stamp_dir/$3" ]; then echo "[$(date -Is)] HEAVY=catchup_skip reason=already_attempted missed_slot=$3"; exit 0; fi
    date -Is > "$stamp_dir/$3"
    set -- "$1" catchup
  fi
  echo "[$(date -Is)] HEAVY=catchup block=${2:-?}"
fi
export KG_IG=0
export KG_SERVICE_DB="${KG_SERVICE_DB:-$KG_HOME/data_store/kg_service.db}"
echo "[$(date -Is)] start block=${2:-manual} until=$1"
# cron wraps this script in `timeout -k 60 ...`. exec so SIGTERM/SIGKILL reach the
# Python process; a signal to the shell alone left the interpreter running and the
# night/midday blocks finished 1-2 hours late.
exec python3 -m kg_collect.heavy --db "$KG_SERVICE_DB" run --until "$1" --block "${2:-manual}" ${3:-} 2>>data_store/logs/heavy_crawl.err
