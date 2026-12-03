#!/usr/bin/env bash
# Run in the gaps documented in docs/data/EXTRACT_DRAIN_DESIGN.md (Asia/Seoul).
set -euo pipefail
export KG_HOME="${KG_HOME:-/workspace/kitchen-genome}"
cd "$KG_HOME"
export PYTHONPATH=daemon
DB="${KG_SERVICE_DB:-$KG_HOME/data_store/kg_service.db}"
AI_ARGS=()
[ "${KG_DEEPSEEK:-1}" != 1 ] || AI_ARGS=(--deepseek)
UNTIL=$(TZ=Asia/Seoul date +%H:50)
exec python3 -m kg_collect --db "$DB" extract-drain --until "$UNTIL" "${AI_ARGS[@]}"
