#!/usr/bin/env bash
set -euo pipefail

script="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_rq3.py"
if [[ ${1:-} == infer || ${1:-} == evaluate || ${1:-} == --help ]]; then
    exec "${PY:-python3}" "$script" "$@" --part consensus
fi
if [[ ${EVAL_ONLY:-0} != 1 ]]; then
    "${PY:-python3}" "$script" infer --part consensus "$@"
fi
exec "${PY:-python3}" "$script" evaluate --part consensus --source fresh "$@"
