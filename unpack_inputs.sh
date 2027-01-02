#!/usr/bin/env bash
# Re-create the large input datasets that are stored as .xz in this repository.
# Safe to run repeatedly: files that already exist with the expected md5 are skipped.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

md5_of() {
    if command -v md5sum >/dev/null; then md5sum "$1" | cut -d' ' -f1; else md5 -q "$1"; fi
}

unpack() {
    local rel="$1" expected_md5="$2"
    local src="$ROOT/$rel.xz" dst="$ROOT/$rel"
    if [ ! -f "$src" ]; then
        echo "[error] $rel.xz not found" >&2
        exit 1
    fi
    if [ -f "$dst" ] && [ "$(md5_of "$dst")" = "$expected_md5" ]; then
        echo "[ok]     $rel"
        return 0
    fi
    echo "[unpack] $rel"
    command -v xz >/dev/null 2>&1 || { echo "xz not found; please install xz-utils" >&2; exit 1; }
    local tmp="${dst}.tmp.$$"
    xz -dc "$src" > "$tmp"
    local got_md5
    got_md5="$(md5_of "$tmp")"
    if [ "$got_md5" != "$expected_md5" ]; then
        echo "[error] checksum mismatch for $rel: $got_md5 != $expected_md5" >&2
        rm -f "$tmp"
        exit 1
    fi
    mv "$tmp" "$dst"
}

# RQ1 retrieval source: all developer-written unit tests of the Defects4J subject bugs.
unpack "datasets/human_written_prefixes/defects4j_all_uts.jsonl" \
        "69c51fa2a55c99aa71e65a4745a9f688"

# RQ2 input: EvoSuite-generated test skeletons (2212 @Test methods, 223 bugs).
# The same file is consumed from two locations.
unpack "datasets/evosuite_prefixes/evosuite_generation_normal_inputs.jsonl" \
        "62a2d628639a6b837c292cae8e03883d"
if [ ! -f "$ROOT/datasets/evosuite_prefixes/evosuite_generation_normal_inputs.jsonl" ]; then
    echo "[skip]   copy to RQ2/results/rq2_evosuite_baselines (source missing)"
elif [ ! -f "$ROOT/RQ2/results/rq2_evosuite_baselines/evosuite_generation_normal_inputs.jsonl" ] || \
     [ "$(md5_of "$ROOT/RQ2/results/rq2_evosuite_baselines/evosuite_generation_normal_inputs.jsonl")" != "62a2d628639a6b837c292cae8e03883d" ]; then
    echo "[copy]   RQ2/results/rq2_evosuite_baselines/evosuite_generation_normal_inputs.jsonl"
    mkdir -p "$ROOT/RQ2/results/rq2_evosuite_baselines"
    cp "$ROOT/datasets/evosuite_prefixes/evosuite_generation_normal_inputs.jsonl" \
       "$ROOT/RQ2/results/rq2_evosuite_baselines/evosuite_generation_normal_inputs.jsonl"
fi

# UTGen_LLM base UTs used by the as-gen integration experiments.
unpack "RQ2/scripts/evosuite_integration/resources/integration_llm_base_uts_v2.jsonl" \
        "d4c7a23fd80b852507a9865af2f0b62f"

# LLM-generated candidates (input of RQ1/scripts/test_execution/main_AG.py).
unpack "datasets/human_written_prefixes/evaluation/defects4j_inputs_with_candidates.jsonl" \
        "1ade4790f199490158d4837bcefd074e"

"${PY:-python3}" "$ROOT/unpack_results.py"
echo "All inputs and reports are ready."
