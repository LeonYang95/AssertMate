#!/usr/bin/env bash
# Run the four RQ2 stages for the selected AssertMate repeats.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PY="${PY:-python3}"
BASE="${BASE:-$ROOT/runs/RQ2}"
PROJECTS="${PROJECTS:-Cli Closure Codec Collections Compress Csv Jsoup Lang Math Mockito Time}"
START="${START:-1}"
N="${N:-5}"
LIMIT="${LIMIT:-0}"
BUG_IDS="${BUG_IDS:-}"
if [[ "${SMOKE:-0}" == 1 ]]; then
    START=1
    N=1
    LIMIT=2
    PROJECTS=Cli
    BUG_IDS=Cli_12
fi

cmd=("$PY" "$ROOT/RQ2/scripts/run_rq2.py")
common=(--method assertmate --runs "$START-$N" --out "$BASE" --workers "${NUM_PROCESS:-10}")
if [[ "${EVAL_ONLY:-0}" != 1 ]]; then
    "${cmd[@]}" infer "${common[@]}" --temperature "${TEMPERATURE:-1.0}" --limit "$LIMIT" --bug-ids "$BUG_IDS"
    "${cmd[@]}" inject "${common[@]}" --source fresh
fi
"${cmd[@]}" evaluate "${common[@]}" --projects "$PROJECTS"
"${cmd[@]}" stats "${common[@]}" --source fresh
