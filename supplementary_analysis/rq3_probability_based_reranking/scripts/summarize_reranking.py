"""Recompute the paired F@1 and C@1 statistics from candidate execution logs."""

import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
UT = HERE.parents[1] / "RQ1/scripts/test_execution"
EVALUATION = HERE.parents[1] / "datasets/human_written_prefixes/evaluation"
DEFAULT_INPUT = HERE / "results/logprobs_defects4j_v100/candidate_executions"
DEFAULT_OUTPUT = HERE.parents[1] / "runs/supplementary_analysis/rq3_probability_based_reranking/selection.csv"
sys.path.insert(0, str(UT))

from utils.UTCandidateExecutor import DEFAULT_EXCLUDED_BUG_IDS, read_jsonl, summarize


def scored_pairs():
    pairs = set(map(int, (EVALUATION / "RQ1_FM_TP_pair_ids.txt").read_text().split()))
    with (EVALUATION / "defects4j_inputs.jsonl").open(encoding="utf-8") as stream:
        bugs = {i: json.loads(line)["bug_id"] for i, line in enumerate(stream) if i in pairs}
    if bugs.keys() != pairs:
        raise ValueError("The pair IDs do not match the comparison file")
    return {i: bug for i, bug in bugs.items() if bug not in DEFAULT_EXCLUDED_BUG_IDS}


def selection_rows(directory):
    pairs = scored_pairs()
    valid = set((EVALUATION / "RQ1_bug_ids.txt").read_text().split())
    for agent in ("NaiveGenerator", "RAGGenerator", "FourStepCoTGenerator"):
        stem = f"first_round_multiple_responses-{agent}-results"
        path = directory / f"{stem}-candidate-executions.jsonl"
        if path.is_file():
            records = read_jsonl(path)
            keys = {(row["id"], row["candidate_index"]) for row in records}
            if len(keys) != len(records) or keys != {(i, k) for i in pairs for k in range(5)}:
                raise ValueError(f"{path}: expected exactly five candidates per evaluated pair")
            if any(row["member"] != agent or row["bug_id"] != pairs[row["id"]] or
                   row["candidate_pool_size"] != 5 or row["score"] is None for row in records):
                raise ValueError(f"{path}: invalid candidate metadata or score")
            stats = summarize(records, 5)
        else:
            path = directory / f"{stem}-selection-summary.json"
            stats = json.loads(path.read_text(encoding="utf-8"))
            if (Path(stats["source_file"]).name != f"{stem}.jsonl" or
                    stats["candidate_limit"] != 5 or stats["sample_count"] != len(pairs) or
                    stats["candidate_count"] != 5 * len(pairs) or
                    stats["candidate_pool_size_distribution"] != {"5": len(pairs)}):
                raise ValueError(f"{path}: invalid candidate summary")
        if stats["execution_error_or_timeout_count"]:
            raise ValueError(f"{path}: tool errors or timeouts occurred")
        for label, key in (("F@1", "first_at_1"), ("C@1", "confidence_at_1")):
            outcome = stats["selectors"][key]
            detected = len(valid.intersection(outcome["detected_bugs"]))
            yield dict(agent=agent, selector=label, pairs=outcome["sample_count"],
                       CSR=outcome["compile_rate"], PR=outcome["pass_rate"],
                       detecting_pair_rate=outcome["bug_detection_rate"],
                       detected_bugs=detected, valid_bugs=len(valid), BDR=detected / len(valid),
                       preparation_failures=stats["preparation_failure_count"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--csv", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    rows = list(selection_rows(args.input_dir))
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    with args.csv.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print("Agent                 Rule     CSR       PR   Pair hit       BDR")
    for row in rows:
        print("{agent:21} {selector:4} {CSR:8.2%} {PR:8.2%} {detecting_pair_rate:9.2%} {BDR:9.2%}".format(**row))
    print(args.csv)


if __name__ == "__main__":
    main()
