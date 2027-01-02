import argparse
import csv
import gzip
import json
import statistics
import sys
from itertools import combinations
from pathlib import Path

DEFAULT_RESULTS = Path(__file__).resolve().parents[3] / "runs/supplementary_analysis/rq3_single_perspective_variants"
SETTINGS = ("CoTA-only", "CGA-only", "RAGA-only")
METRICS = {
    "Oracle Pass Rate@3": "oracle_pass_at_3",
    "Pairwise Error Overlap": "pairwise_error_overlap",
    "CSR": "CSR",
    "PR": "PR",
    "BDR": "BDR",
}


def pre_metrics(rows):
    if not rows or any(len(group) != 3 for group in rows.values()):
        raise ValueError("Expected three evaluated winners per scored input")
    result = {"n": len(rows)}
    for prefix, field in (("", "passed"), ("strict_", "executed_pass")):
        errors = [{i for i, group in rows.items() if not group[g][field]} for g in range(3)]
        hits = len(rows) - len(set.intersection(*errors))
        pairs = []
        for a, b in combinations(range(3), 2):
            both = len(errors[a] & errors[b])
            either = len(errors[a] | errors[b])
            pairs.append(dict(groups=[a + 1, b + 1], both_wrong=both, either_wrong=either,
                              jaccard=both / either if either else None, joint_rate=both / len(rows)))
        ratios = [p["jaccard"] for p in pairs if p["either_wrong"]]
        result[prefix + "oracle_hits"] = hits
        result[prefix + "oracle_pass_at_3"] = hits / len(rows)
        result[prefix + "pairs"] = pairs
        result[prefix + "pairwise_error_overlap"] = statistics.mean(ratios) if ratios else None
        result[prefix + "mean_joint_error_rate"] = statistics.mean(p["joint_rate"] for p in pairs)
    return result


def post_metrics(rows, valid):
    if not rows or not valid:
        raise ValueError("Missing scored inputs or valid bugs")
    result = {"n": len(rows), "valid_bugs": len(valid)}
    for metric, field in (("CSR", "compiled"), ("PR", "passed"), ("strict_PR", "executed_pass")):
        count = sum(row[field] for row in rows.values())
        result[metric + "_count"] = count
        result[metric] = count / len(rows)
    for prefix, field in (("", "passed"), ("strict_", "executed_pass")):
        hits = {r["bug"] for r in rows.values() if r[field] and r["buggy_assertion"]} & valid
        result[prefix + "detected_bugs"] = sorted(hits)
        result[prefix + "BDR"] = len(hits) / len(valid)
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def records(folder, stage):
    path = folder / "records" / f"{stage}.json"
    if path.exists():
        yield from read_json(path)
    else:
        with gzip.open(folder / f"{stage}.jsonl.gz", "rt", encoding="utf-8") as stream:
            yield from map(json.loads, stream)


def outcomes(folder, stage, seed, ids):
    by_setting = {name: {} for name in SETTINGS}
    for row in records(folder, stage):
        name, i = row["setting"], row["id"]
        if row["seed"] != seed or name not in by_setting or i in by_setting[name]:
            raise ValueError(f"{folder}/{stage}: unexpected or duplicate record {name}, {i}")
        if stage == "pre_judge":
            data = row["groups"]
            if row["oracle_pass"] != any(g["passed"] for g in data):
                raise ValueError(f"{folder}: incorrect Oracle label for {name}, {i}")
        else:
            data = row["outcome"]
        by_setting[name][i] = data
    if any(set(group) != ids for group in by_setting.values()):
        raise ValueError(f"{folder}/{stage}: scored IDs do not match plan.json")
    return by_setting


def round_metrics(folder, plan):
    seed, valid = plan["seed"], set(plan["valid"])
    ids = set(plan["scored_ids"])
    pre = outcomes(folder, "pre_judge", seed, ids)
    post = outcomes(folder, "post_judge", seed, ids)
    return [dict(seed=seed, setting=name, pre=pre_metrics(pre[name]), post=post_metrics(post[name], valid))
            for name in SETTINGS]


def collect(root):
    rounds = {}
    reference = None
    for folder in sorted(root.glob("round-*")):
        if not folder.is_dir():
            continue
        if not (folder / "completed.json").is_file():
            print(f"Skipping unfinished round {folder.name}", file=sys.stderr)
            continue
        done = read_json(folder / "completed.json")
        seed = done["seed"]
        if seed in rounds:
            raise ValueError(f"{folder}: duplicate seed {seed}")
        runs = {r["setting"]: r for r in done["runs"]}
        if len(done["runs"]) != len(SETTINGS) or set(runs) != set(SETTINGS):
            raise ValueError(f"{folder}: expected all three settings exactly once")
        if any(r["seed"] != seed for r in runs.values()):
            raise ValueError(f"{folder}: inconsistent seed")
        if (folder / "plan.json").is_file():
            plan = read_json(folder / "plan.json")
            signature = tuple(frozenset(plan[k]) for k in ("ids", "scored_ids", "valid"))
            if seed != plan["seed"] or (reference is not None and signature != reference):
                raise ValueError(f"{folder}: incompatible input or evaluation plan")
            reference = signature
            if done["samples"] != dict.fromkeys(SETTINGS, 15 * len(signature[0])):
                raise ValueError(f"{folder}: expected 3 x 5 samples per input and setting")
            if (folder / "records").is_dir() or any(folder.glob("*_judge.jsonl.gz")):
                for row in round_metrics(folder, plan):
                    if row != runs[row["setting"]]:
                        raise ValueError(f"{folder}: records disagree with completed.json for {row['setting']}")
        rounds[seed] = runs
    if not rounds:
        raise ValueError(f"No completed rounds in {root}")
    return rounds


def summarize(rounds):
    rows = []
    for name in SETTINGS:
        for metric, field in METRICS.items():
            stage = "post" if metric in ("CSR", "PR", "BDR") else "pre"
            values = [rounds[seed][name][stage][field] for seed in sorted(rounds)]
            pct = [None if x is None else x * 100 for x in values]
            row = {"method": name, "metric": metric}
            row.update({f"run_{n}_pct": x for n, x in enumerate(pct, 1)})
            defined = None not in pct
            row["mean_pct"] = statistics.mean(pct) if defined else None
            row["population_sd_pp"] = statistics.pstdev(pct) if defined else None
            row["sample_sd_pp"] = statistics.stdev(pct) if defined and len(pct) > 1 else None
            rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description="Single-perspective variant means and population SD in percentage points")
    parser.add_argument("results", nargs="?", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--csv", type=Path, help="Write per-run percentages, mean, population SD and sample SD")
    args = parser.parse_args()
    rounds = collect(args.results)
    rows = summarize(rounds)
    print(f"Completed rounds: {len(rounds)}. Seeds in column order: {', '.join(map(str, sorted(rounds)))}")
    print("| Method | " + " | ".join(METRICS) + " |")
    print("|---|" + "---:|" * len(METRICS))
    for name in SETTINGS:
        cells = [name]
        for row in rows:
            if row["method"] == name:
                cells.append("N/A" if row["mean_pct"] is None else
                             f"{row['mean_pct']:.2f} ± {row['population_sd_pp']:.2f}")
        print("| " + " | ".join(cells) + " |")
    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with args.csv.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
