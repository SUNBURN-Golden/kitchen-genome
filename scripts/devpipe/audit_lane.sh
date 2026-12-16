#!/usr/bin/env bash
# Usage: audit_lane.sh <merged_pr_count>  -> prints the audit lane for this checkpoint.
# Every audit_every_prs merged PRs: alternate audit_rotation (astra high, neon high).
# If the neon turn hits quota (run_stage exit 75), the caller reruns with audit_neon_exhausted_fallback.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
python3 - "$HERE/config/dev_lanes.json" "$1" <<'PY'
import json,sys
c=json.load(open(sys.argv[1])); n=int(sys.argv[2]); every=c["audit_every_prs"]
if n<=0 or n%every: sys.exit(1)
rot=c["audit_rotation"]; print(rot[(n//every-1)%len(rot)])
PY
