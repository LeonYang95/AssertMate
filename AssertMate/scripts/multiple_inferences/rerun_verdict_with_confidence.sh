#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
"${PY:-python3}" "$root/RQ1/scripts/run_rq1.py" judge "$@"
exec "${PY:-python3}" "$root/RQ1/scripts/run_rq1.py" evaluate "$@"
