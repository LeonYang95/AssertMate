#!/bin/bash
# Sequential one-pass re-evaluation of the RQ1 baselines.
#
# Do NOT run two methods concurrently: they share the same Defects4J
# <bug>/fixed and <bug>/buggy worktrees.  Within a method, the Python driver
# parallelises across bugs only, which is safe.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="${PY:-python3}"
if [[ "$#" == 0 ]]; then
    set -- EditAS
fi

for method in "$@"; do
    echo "=================================================="
    echo "START $method $(date '+%Y-%m-%dT%H:%M:%S%z')"
    echo "=================================================="
    "$PY" "$REPO/scripts/analysis/rerun_baseline_per_instance.py" \
        --method "$method" \
        --workers "${UTEXECUTOR_WORKERS:-4}" \
        --skip-existing \
        --log-level WARNING
    echo "DONE $method $(date '+%Y-%m-%dT%H:%M:%S%z')"
done

echo "ALL BASELINES DONE $(date '+%Y-%m-%dT%H:%M:%S%z')"
