#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
UTGEN_DIR="${ROOT}/RQ1/scripts/test_execution"

INPUT_BASE="${1:-${INPUT_BASE:-${SCRIPT_DIR}/../results/logprobs_defects4j_v100}}"
OUTPUT_BASE="${2:-${OUTPUT_BASE:-${ROOT}/runs/supplementary_analysis/rq3_probability_based_reranking/candidates}}"
PYTHON_BIN="${PYTHON_BIN:-${PY:-python3}}"
COMPARISON_FILE="${UTGEN_COMPARISON_FILE:-${ROOT}/datasets/human_written_prefixes/evaluation/defects4j_inputs.jsonl}"
D4J_BASE="${D4J_PROJECTS:-${D4J_PROJECT_BASE:-${D4J_HOME:-${ROOT}/runs}/d4j_projects}}"
CANDIDATE_LIMIT="${CANDIDATE_LIMIT:-5}"
WORKERS="${UTEXECUTOR_WORKERS:-4}"
TIMEOUT="${UTEXECUTOR_TIMEOUT:-600}"

files=()
for member in NaiveGenerator RAGGenerator FourStepCoTGenerator; do
  input_file="${INPUT_BASE}/first_round_multiple_responses-${member}-results.jsonl"
  if [[ ! -s "${input_file}" ]]; then
    echo "Expected a packed candidate file at ${input_file}" >&2
    exit 1
  fi
  files+=("${input_file}")
done

for input_file in "${files[@]}"; do
  base_name="$(basename "${input_file}" .jsonl)"
  command=(
    "${PYTHON_BIN}" "${UTGEN_DIR}/utils/UTCandidateExecutor.py"
    --input "${input_file}"
    --comparison-file "${COMPARISON_FILE}"
    --d4j-project-base "${D4J_BASE}"
    --output "${OUTPUT_BASE}/${base_name}-candidate-executions.jsonl"
    --summary-output "${OUTPUT_BASE}/${base_name}-selection-summary.json"
    --candidate-limit "${CANDIDATE_LIMIT}"
    --workers "${WORKERS}"
    --timeout "${TIMEOUT}"
  )
  if [[ -n "${TEST_PREFIX_SOURCE:-}" ]]; then
    command+=(--test-prefix-source "${TEST_PREFIX_SOURCE}")
  fi
  if [[ -n "${UTGEN_PATH_REMAP:-}" ]]; then
    command+=(--path-remap "${UTGEN_PATH_REMAP}")
  fi
  if [[ "${ALL_BUGS_FOR_DETECTION:-0}" == "1" ]]; then
    command+=(--all-bugs-for-detection)
  fi
  if [[ "${FULL_SUITE:-0}" == "1" ]]; then
    command+=(--full-suite)
  fi
  "${command[@]}"
done
