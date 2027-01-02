#!/usr/bin/env bash
# Wait for the CoT 15-sample generation to finish, then run UTExecutor on the
# merged result in the same directory.
#
# Usage:
#   nohup bash run_ut_after_generation.sh <generation_pid> <result_dir> <log> &
set -uo pipefail

GEN_PID="${1:-11259}"
RESULT_DIR="${2:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/results/CoT_15sample}"
LOG="${3:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/CoT_15sample_ut_run.log}"

export JAVA_HOME=/data/yanglin/huyanglin/jdk1.8.0_242
export PATH="$JAVA_HOME/bin:/data/yanglin/huyanglin/defects4j/framework/bin:$PATH"
# Locally extracted Perl modules (DBI/DBD::CSV/JSON/URI); no global install.
export PERL5LIB="/data/yanglin/conda/perl5/root/usr/lib/x86_64-linux-gnu/perl5/5.38:/data/yanglin/conda/perl5/root/usr/share/perl5${PERL5LIB:+:$PERL5LIB}"

PY=/data/yanglin/conda/miniconda3/envs/vllm-cu128/bin/python
UT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../scripts/test_execution" && pwd)"
MERGED="$RESULT_DIR/first_round_multiple_responses-FourStepCoTGenerator-results.jsonl"
D4J_RESULT_DB=/data/yanglin/huyanglin/defects4j/framework/result_db

exec >>"$LOG" 2>&1
echo "============================================================"
echo "UT watcher started at $(date)"
echo "generation PID: $GEN_PID"
echo "result dir: $RESULT_DIR"

while kill -0 "$GEN_PID" 2>/dev/null; do
    sleep 30
done
echo "generation process exited at $(date)"

if [ ! -f "$MERGED" ]; then
    echo "ERROR: merged result file not found: $MERGED"
    exit 1
fi
LINES=$(wc -l < "$MERGED")
echo "merged result lines: $LINES"
if [ "$LINES" -eq 0 ]; then
    echo "ERROR: merged result is empty"
    exit 1
fi

# defects4j's framework loads DBI/DBD::CSV at startup.  Wait for the user to
# install the Perl dependencies if they are missing.
for i in $(seq 1 120); do
    if perl -MDBI -MDBD::CSV -MJSON -MJSON::Parse -MURI -e '1' 2>/dev/null; then
        echo "Perl dependencies OK"
        break
    fi
    echo "waiting for Perl DBI/DBD::CSV/JSON/JSON::Parse/URI ($i/120) at $(date)"
    sleep 60
done
if ! perl -MDBI -MDBD::CSV -MJSON -MJSON::Parse -MURI -e '1' 2>/dev/null; then
    echo "ERROR: Perl dependencies still missing; cannot run defects4j."
    echo "Install with: apt-get install -y libdbi-perl libdbd-csv-perl libjson-perl libjson-parse-perl liburi-perl"
    exit 1
fi

mkdir -p "$D4J_RESULT_DB"

cd "$UT_ROOT" || exit 1
echo "running CoT-only UTExecutor at $(date)"
"$PY" "$UT_ROOT/../../../AssertMate/scripts/multiple_evaluate/run_ut_cot_only.py" \
    --input_base "$RESULT_DIR" --workers 10
RC=$?
echo "UTExecutor finished at $(date), exit=$RC"
exit $RC
