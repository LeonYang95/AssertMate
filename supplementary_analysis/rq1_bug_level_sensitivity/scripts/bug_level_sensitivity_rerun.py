#!/usr/bin/env python3
"""Bug-level RQ1 analysis using the per-instance baseline re-evaluation.

The original five-run baseline ``-res.json`` files do not store per-instance
``compiled_ids``.  ``rerun_baseline_per_instance.py`` re-evaluated every
candidate and wrote ``results/rq1_effectiveness/per_instance/<method>.jsonl`` with
per-instance ``compiled``, ``passed`` and ``buggy_failed`` flags.  This script
turns those records into bug-level CSR/PR/BDR and repeats the paired analysis
against AssertMate (TECH).

It also prints the existing five-run aggregate values next to the rerun values,
so provenance differences (notably EditAS compile rate) are visible rather
than silently overwritten.

Usage:
    python3 supplementary_analysis/rq1_bug_level_sensitivity/scripts/bug_level_sensitivity_rerun.py
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from collections import Counter
from types import SimpleNamespace
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_bls():
    path = os.path.join(HERE, "bug_level_sensitivity.py")
    import sys
    spec = importlib.util.spec_from_file_location("bls", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["bls"] = module
    spec.loader.exec_module(module)
    return module


bls = _load_bls()

METHOD_FILES = {
    "ChatAssert": "ChatAssert.jsonl",   # BaselineRAGGenerator Qwen32B, per group field
    "ChatAssert-proper": "ChatAssert-proper.jsonl",  # true ChatAssert generation
    "EditAS": "EditAS.jsonl",
    "RetriGen": "RetriGen.jsonl",
    "TOGLL": "TOGLL.jsonl",
}


def load_rerun_method(
    name: str, path: str, dataset
) -> Tuple[bls.MethodData, dict, dict]:
    records = bls.read_rerun_rows(path, dataset)

    passed_ids = [int(r["id"]) for r in records if int(r.get("passed") or 0)]
    compiled_ids = [int(r["id"]) for r in records if int(r.get("compiled") or 0)]
    buggy_failed_ids = [
        int(r["id"]) for r in records if int(r.get("buggy_failed") or 0)
    ]
    detected = sorted({
        r["bug"] for r in records
        if int(r.get("passed") or 0) and int(r.get("buggy_failed") or 0)
    })

    method = bls.MethodData(name=name)
    # The rerun is one deterministic pass; replicate it across the five run
    # slots so that the shared matrix helpers can be reused unchanged.
    for run in dataset.runs:
        method.pr[run] = {"passed_ids": passed_ids}
        method.csr[run] = {"compiled_ids": compiled_ids}
        method.bdr[run] = {"detected_bugs": detected}
    method.has_csr = True
    method.bdr_evaluated = True

    stats = {
        "records": len(records),
        "errors": sum(1 for r in records if r.get("error")),
        "compiled": len(compiled_ids),
        "passed": len(passed_ids),
        "buggy_failed": len(buggy_failed_ids),
        "detected": len(detected),
    }
    payload = {
        "method": name,
        "source_jsonl": path,
        "n_records": len(records),
        "compiled_ids": compiled_ids,
        "passed_ids": passed_ids,
        "buggy_failed_ids": buggy_failed_ids,
        "detected_bugs": detected,
    }
    return method, stats, payload


def write_csv(path: str, rows: List[dict], fields: Sequence[str]) -> None:
    import csv
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=bls.DEFAULT_REPO_ROOT)
    parser.add_argument(
        "--per-instance-dir",
        default=os.path.join(bls.DEFAULT_REPO_ROOT, "results", "rq1_effectiveness", "per_instance"),
    )
    parser.add_argument(
        "--out-dir",
        default=bls.DEFAULT_OUTPUT / "bug_level_analysis_rerun",
    )
    parser.add_argument("--n-boot", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=20261124)
    parser.add_argument(
        "--methods", default=",".join(METHOD_FILES),
        help="Comma-separated subset of " + ",".join(METHOD_FILES),
    )
    args = parser.parse_args()

    repo = args.repo_root
    dataset_args = SimpleNamespace(
        repo_root=repo,
        runs="1,2,3,4,5",
        bug_mapping=bls.DEFAULT_BUG_MAPPING,
        executor=bls.DEFAULT_EXECUTOR,
        n_boot=args.n_boot,
        seed=args.seed,
        baseline_dir=os.path.join(repo, "results", "rq1_effectiveness", "baseline_summaries"),
    )
    dataset = bls.build_dataset(dataset_args)
    ours = dataset.methods["AssertMate (TECH)"]
    multi_bugs = [
        bug for bug, count in zip(dataset.bug_names, dataset.bug_n) if count >= 2
    ]
    valid_set = set(dataset.all_valid_bugs)
    candidates_valid = int(sum(
        count for bug, count in zip(dataset.bug_names, dataset.bug_n)
        if bug in valid_set
    ))
    candidates_nonvalid = len(dataset.instance_ids) - candidates_valid
    bugs_nonvalid = len(dataset.bug_names) - len(dataset.valid_present)
    bugs_absent = len(dataset.all_valid_bugs) - len(dataset.valid_present)

    reruns: Dict[str, bls.MethodData] = {}
    rerun_stats: Dict[str, dict] = {}
    md: List[str] = []
    summary_rows: List[dict] = []
    paired_rows: List[dict] = []

    md.append("# Bug-level RQ1 analysis with per-instance baseline re-evaluation\n")
    md.append(
        f"- Evaluated instances: {len(dataset.instance_ids)}\n"
        f"- Distinct bug ids among these instances: {len(dataset.bug_names)} "
        f"({len(dataset.valid_present)} inside the paper's valid set, "
        f"{bugs_nonvalid} outside it)\n"
        f"- Valid benchmark bugs: {len(dataset.all_valid_bugs)} "
        f"({len(dataset.valid_present)} represented, {bugs_absent} absent)\n"
        f"- Candidates on represented valid bugs: {candidates_valid}; "
        f"candidates on out-of-scope bugs: {candidates_nonvalid}\n"
        f"- Bootstrap: {args.n_boot} percentile replicates; seed {args.seed}; "
        f"endpoints 2.5/97.5\n"
        f"- Baseline rerun directory: `{args.per_instance_dir}`\n"
    )
    md.append(
        "\n**Scope note.** The `163` above is the number of distinct bug ids "
        "in the raw 646 candidates, not the benchmark size.  The paper's "
        "valid set has 112 bugs, of which 101 have candidates here.  For the "
        "paper's 112-bug scope use the `valid_101` CSR/PR rows (441 "
        "candidates) and the `valid_112`/`valid_101_present` BDR rows; the "
        "`all_163` rows are the unfiltered view over all 646 candidates "
        "(205 of which belong to 62 bugs outside `valid_bug_ids`).\n"
    )
    md.append(
        "\n## 0. Statistical protocol\n"
        "- **Unit:** bug. For each method and run, `CSR_b` and `PR_b` are "
        "successes(bug) / instances(bug); `BDR_b` is 1 if any candidate for "
        "the bug is detected, else 0 (112 valid bugs, 101 represented).\n"
        "- **Paired statistic:** `d_b = mean_r(AssertMate[r,b] - Baseline[b])`; "
        "the baseline rerun is one deterministic pass, so its value is "
        "constant across `r`; `Delta = mean_b d_b`.\n"
        "- **Primary 95% CI:** percentile bootstrap over bugs, "
        f"B={args.n_boot}, resampling bugs with replacement; endpoints are the "
        "2.5th and 97.5th percentiles (`numpy.percentile`, linear "
        "interpolation). No BCa correction is applied.\n"
        "- **Nested CI:** resamples bugs and runs with multinomial weights, "
        f"B={args.n_boot}, same 2.5/97.5 endpoints.\n"
        f"- **Seed:** {args.seed}. Each statistic gets an independent "
        "deterministic sub-seed `seed ^ crc32(token)`, where the token "
        "contains method/metric/scope/source (and `numpy.random.default_rng` "
        "is used).\n"
        "- **Wilcoxon:** two-sided signed-rank test, "
        "`zero_method='wilcox'` (zero differences dropped), "
        "`correction=False`, `method='auto'` (normal approximation for "
        "n>50; SciPy 1.18.1).\n"
        "- **Effect size:** matched-pairs rank-biserial "
        "`(W+ - W-) / (W+ + W-)`, using **average ranks** of `|d_b|` after "
        "dropping zero differences.\n"
        "- **Multiplicity:** all CIs and p-values are per-comparison and "
        "unadjusted; no Holm/Bonferroni correction.\n"
        "- **Run variance:** the rerun baseline is one pass, so the CI "
        "reflects between-bug variability, not run-to-run evaluation "
        "variance. The old five-run report additionally provides a nested "
        "bug x run bootstrap.\n"
    )

    # ------------------------------------------------------------------
    # Load reruns
    # ------------------------------------------------------------------
    md.append("\n## 1. Rerun validation\n")
    md.append(
        "`Compiled` is the number of records with `compiled=1` and is the "
        "per-instance numerator of CSR. The complete id lists are exported "
        "in the output directory as `<method>-ids.json`.\n"
    )
    md.append(
        "| Method | Records | Errors | Compiled | Passed | Buggy-failed | "
        "Detected bugs |\n"
        "|---|---:|---:|---:|---:|---:|---:|\n"
    )
    os.makedirs(args.out_dir, exist_ok=True)
    selected = [m.strip() for m in args.methods.split(",") if m.strip()]
    unknown = [m for m in selected if m not in METHOD_FILES]
    if unknown:
        raise SystemExit(f"Unknown methods: {unknown}")
    id_rows: List[dict] = []
    for name in selected:
        filename = METHOD_FILES[name]
        path = os.path.join(args.per_instance_dir, filename)
        method, stats, payload = load_rerun_method(name, path, dataset)
        reruns[name] = method
        rerun_stats[name] = stats
        ids_path = os.path.join(args.out_dir, f"{name}-ids.json")
        with open(ids_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        stats["ids_file"] = ids_path
        md.append(
            f"| {name} | {stats['records']} | {stats['errors']} | "
            f"{stats['compiled']} | {stats['passed']} | "
            f"{stats['buggy_failed']} | {stats['detected']} |\n"
        )
        id_rows.append({
            "method": name,
            "jsonl": path,
            "ids_file": ids_path,
            "records": stats["records"],
            "compiled_ids": stats["compiled"],
            "passed_ids": stats["passed"],
            "buggy_failed_ids": stats["buggy_failed"],
            "detected_bugs": stats["detected"],
        })

    md.append("\n### 1b. Per-instance id lists\n")
    md.append(
        "The rerun **does** have per-instance compiled ids; they are the "
        "`compiled_ids` arrays in the files below. `detected_bugs` is the "
        "intersection of `passed_ids` and `buggy_failed_ids` at bug level.\n"
    )
    md.append(
        "| Method | Records | compiled_ids | passed_ids | buggy_failed_ids | "
        "detected_bugs | ID file |\n"
        "|---|---:|---:|---:|---:|---:|---|\n"
    )
    for row in id_rows:
        md.append(
            f"| {row['method']} | {row['records']} | {row['compiled_ids']} | "
            f"{row['passed_ids']} | {row['buggy_failed_ids']} | "
            f"{row['detected_bugs']} | `{row['ids_file']}` |\n"
        )

    # ------------------------------------------------------------------
    # Descriptive comparison: rerun vs existing five-run aggregates
    # ------------------------------------------------------------------
    md.append("\n## 2. Rerun versus existing five-run aggregates\n")
    md.append(
        "The **Existing 5-run** column comes from "
        "`results/rq1_effectiveness/baseline_summaries/*-res*.json`. Those artifacts do not store "
        "per-instance `compiled_ids`, so only their aggregate `compile_rate` "
        "is available. The **Rerun** column is computed from the per-instance "
        "`compiled` flags in `results/rq1_effectiveness/per_instance/<method>.jsonl` "
        "(and exported as `<method>-ids.json`).\n"
    )
    md.append(
        "| Method | Metric | Existing 5-run | Rerun | Rerun bug-level [95% CI] |\n"
        "|---|---|---:|---:|---|\n"
    )
    for name, method in reruns.items():
        old = dataset.methods.get(name)
        for metric in ("CSR", "PR", "BDR"):
            old_agg = None
            if old is not None:
                if metric == "CSR":
                    old_agg = float(np.mean(
                        [old.pr[r].get("compile_rate", 0.0)
                         for r in dataset.runs]
                    ))
                elif metric == "BDR":
                    # Compute the existing artifact's detection rate directly,
                    # even when bdr_evaluated is false (all-zero artifacts).
                    old_agg = float(np.mean([
                        len(set(old.bdr[r].get("detected_bugs", []))
                            & set(dataset.all_valid_bugs))
                        / len(dataset.all_valid_bugs)
                        for r in dataset.runs
                    ]))
                else:
                    old_rates = bls.assertion_level_rates(dataset, old, metric)
                    old_agg = float(old_rates.mean()) if old_rates is not None else None
            new_agg = float(
                bls.assertion_level_rates(dataset, method, metric).mean()
            )
            bugs = (dataset.all_valid_bugs if metric == "BDR"
                    else dataset.bug_names)
            mat = bls.metric_matrices(dataset, method, metric, bugs)
            bug_mean = float(mat.mean())
            low, high = bls.bootstrap_mean_ci(
                mat.mean(axis=0),
                bls.make_rng(dataset, name, metric, "rerun_bug"),
                dataset.n_boot,
            )
            md.append(
                f"| {name} | {metric} | "
                f"{'n/a' if old_agg is None else f'{100 * old_agg:.2f}%'} | "
                f"{100 * new_agg:.2f}% | {100 * bug_mean:.2f}% "
                f"[{100 * low:.2f}, {100 * high:.2f}] |\n"
            )
            summary_rows.append({
                "method": name, "metric": metric,
                "existing_5run_aggregate": old_agg,
                "rerun_aggregate": new_agg,
                "rerun_bug_level": bug_mean,
                "rerun_bug_ci_low": low,
                "rerun_bug_ci_high": high,
            })

    # ------------------------------------------------------------------
    # Paper scope: valid 101 bugs / valid 112 BDR denominator
    # ------------------------------------------------------------------
    md.append(
        "\n### 2b. Paper scope: 101 represented valid bugs "
        f"({candidates_valid} candidates)\n"
    )
    md.append(
        "This table excludes the 205 candidates (62 bugs) outside the "
        "benchmark's `valid_bug_ids`. BDR is shown both with the paper's "
        "/112 denominator and conditional on the 101 represented valid bugs.\n"
    )
    md.append(
        "| Method | Candidates | CSR agg | CSR bug [95% CI] | PR agg | "
        "PR bug [95% CI] | BDR /112 | BDR /101 present |\n"
        "|---|---:|---:|---|---:|---|---:|---:|\n"
    )
    valid_ids = [
        i for i in dataset.instance_ids
        if dataset.id_to_bug[i] in valid_set
    ]
    valid_id_set = set(valid_ids)
    methods_for_2b = [("AssertMate (TECH)", ours)] + list(reruns.items())
    for name, method in methods_for_2b:
        cells = {}
        for metric in ("CSR", "PR"):
            source = method.pr if metric == "PR" else method.csr
            field = "passed_ids" if metric == "PR" else "compiled_ids"
            aggregates = []
            for run in dataset.runs:
                successes = set(source[run][field]) & valid_id_set
                aggregates.append(len(successes) / len(valid_ids))
            aggregate = float(np.mean(aggregates))
            mat = bls.metric_matrices(
                dataset, method, metric, dataset.valid_present
            )
            bug_mean = float(mat.mean())
            low, high = bls.bootstrap_mean_ci(
                mat.mean(axis=0),
                bls.make_rng(dataset, name, metric, "valid101"),
                dataset.n_boot,
            )
            cells[metric] = (
                f"{100 * aggregate:.2f}%",
                f"{100 * bug_mean:.2f}% [{100 * low:.2f}, {100 * high:.2f}]",
            )
        bdr112 = float(bls.metric_matrices(
            dataset, method, "BDR", dataset.all_valid_bugs
        ).mean())
        bdr101 = float(bls.metric_matrices(
            dataset, method, "BDR", dataset.valid_present
        ).mean())
        md.append(
            f"| {name} | {len(valid_ids)} | {cells['CSR'][0]} | "
            f"{cells['CSR'][1]} | {cells['PR'][0]} | {cells['PR'][1]} | "
            f"{100 * bdr112:.2f}% | {100 * bdr101:.2f}% |\n"
        )

    # ------------------------------------------------------------------
    # Paired comparisons against AssertMate
    # ------------------------------------------------------------------
    md.append("\n## 3. Paired bug-level differences vs AssertMate\n")
    md.append(
        "`d_b = mean_r(AssertMate[r,b]) - Baseline[b]`; the baseline rerun is "
        "one pass, so its value is constant across runs.  CI: bug bootstrap; "
        "test: two-sided paired Wilcoxon signed-rank.  For CSR/PR the first "
        "scope is `valid_101`, the paper's 112-bug benchmark (101 represented); "
        "`all_163` is the unfiltered 646-candidate view.  For BDR, "
        "`valid_112` uses the paper's denominator and `valid_101_present` "
        "drops the 11 structural zeros.\n"
    )
    def note_for(name: str, metric: str, source: str) -> str:
        if source != "rerun":
            return ""
        if name == "EditAS" and metric == "CSR":
            return "raw EditAS outputs do not compile; not the reported 18.25%"
        if name == "EditAS" and metric == "BDR":
            return "BDR=0 because raw EditAS tests do not compile"
        if name in ("RetriGen", "TOGLL") and metric == "BDR":
            return "BDR=0: no buggy-version assertion failures recorded"
        if name == "ChatAssert":
            return "input is BaselineRAGGenerator Qwen32B"
        return ""

    md.append(
        "| Comparator | Metric | Source | Scope | Delta [95% CI] | p | "
        "rank-biserial | W/T/L | n_eff | Note |\n"
        "|---|---|---|---|---|---:|---:|---|---|---|\n"
    )

    comparisons = []
    for name, method in reruns.items():
        comparisons.append((name, method, "rerun"))
    # Add existing five-run PR/BDR comparisons for reference.
    for name in reruns:
        old = dataset.methods.get(name)
        if old is not None:
            comparisons.append((name, old, "existing5"))

    for name, method, source in comparisons:
        for metric in ("CSR", "PR", "BDR"):
            if source == "existing5" and metric == "CSR":
                continue  # existing artifacts do not store compiled ids
            if metric == "BDR" and not method.bdr_evaluated:
                continue
            scopes = (
                [("valid_112", dataset.all_valid_bugs),
                 ("valid_101_present", dataset.valid_present)]
                if metric == "BDR"
                else [("valid_101", dataset.valid_present),
                      ("all_163", dataset.bug_names),
                      (f"multi_{len(multi_bugs)}", multi_bugs)]
            )
            for scope_name, bugs in scopes:
                ours_mat = bls.metric_matrices(dataset, ours, metric, bugs)
                other_mat = bls.metric_matrices(dataset, method, metric, bugs)
                if ours_mat is None or other_mat is None:
                    continue
                d_mat = ours_mat - other_mat
                d_bug = d_mat.mean(axis=0)
                delta = float(d_bug.mean())
                low, high = bls.bootstrap_mean_ci(
                    d_bug,
                    bls.make_rng(dataset, name, metric, scope_name,
                                 source, "bug"),
                    dataset.n_boot,
                )
                stat = bls.wilcoxon_summary(d_bug)
                md.append(
                    f"| {name} | {metric} | {source} | {scope_name} | "
                    f"{100 * delta:+.2f} pp "
                    f"[{100 * low:+.2f}, {100 * high:+.2f}] | "
                    f"{stat['p_value']:.3g} | {stat['rank_biserial']:+.3f} | "
                    f"{stat['wins']}/{stat['ties']}/{stat['losses']} | "
                    f"{stat['n_nonzero']}/{stat['n_bugs']} | "
                    f"{note_for(name, metric, source)} |\n"
                )
                paired_rows.append({
                    "comparator": name, "metric": metric, "source": source,
                    "bug_scope": scope_name, "n_bugs": stat["n_bugs"],
                    "n_nonzero": stat["n_nonzero"],
                    "delta_bug_mean": delta,
                    "bug_ci_low": low, "bug_ci_high": high,
                    "p_wilcoxon": stat["p_value"],
                    "rank_biserial": stat["rank_biserial"],
                    "wins": stat["wins"], "ties": stat["ties"],
                    "losses": stat["losses"],
                    "note": note_for(name, metric, source),
                })

    # ------------------------------------------------------------------
    # Caveats
    # ------------------------------------------------------------------
    md.append("\n## 4. Caveats\n")
    md.append(
        "- **ChatAssert provenance.** `results/rq1_effectiveness/baseline_summaries/ChatAssert-res*.json` "
        "were produced from `outputs/ablation/"
        "first_round_speak_up-BaselineRAGGenerator-results_Qwen32B.jsonl` "
        "(see their `group` field), so the rerun uses that file. The true "
        "ChatAssert generation is kept as `ChatAssert-proper.jsonl` and is not "
        "the row in the paper's table.\n"
    )
    md.append(
        "- **EditAS CSR is not reproducible.** Re-evaluating the raw "
        "`EditAS-Defects4J-1-outputs.json` yields `compiled=0` for all 646 "
        "candidates, matching the original evaluator's own "
        "`EditAS-Defects4J-1-outputs-res.json` (`compile_rate=0.0`), but not "
        "the `18.25%` stored in `results/rq1_effectiveness/baseline_summaries/EditAS-...-res*.json`. "
        "The raw EditAS assertions are token-level and often lowercase "
        "(e.g. `assertequals(...)`), so they do not compile as Java. Do not "
        "report a bug-level EditAS CSR from this rerun as the paper's 18.25%.\n"
    )
    md.append(
        "- **Five-run baseline values are re-evaluations of fixed outputs**, "
        "not independent generations; the rerun adds per-instance compile and "
        "buggy-version information, not generation variance.\n"
    )
    md.append(
        "- **EditAS/RetriGen/TOGLL BDR = 0** in both the rerun and the existing "
        "artifacts: no generated test produced an AssertionError on the buggy "
        "version that also passed on the fixed version. For EditAS this is "
        "partly because the raw assertions do not compile.\n"
    )

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------
    write_csv(
        os.path.join(args.out_dir, "rerun_summary.csv"), summary_rows,
        ["method", "metric", "existing_5run_aggregate", "rerun_aggregate",
         "rerun_bug_level", "rerun_bug_ci_low", "rerun_bug_ci_high"],
    )
    write_csv(
        os.path.join(args.out_dir, "paired_rerun.csv"), paired_rows,
        ["comparator", "metric", "source", "bug_scope", "n_bugs",
         "n_nonzero", "delta_bug_mean", "bug_ci_low", "bug_ci_high",
         "p_wilcoxon", "rank_biserial", "wins", "ties", "losses", "note"],
    )
    with open(os.path.join(args.out_dir, "bug_level_sensitivity_rerun.md"),
              "w", encoding="utf-8") as handle:
        handle.writelines(md)

    print(f"Wrote {args.out_dir}/bug_level_sensitivity_rerun.md")
    print(f"Wrote {args.out_dir}/rerun_summary.csv")
    print(f"Wrote {args.out_dir}/paired_rerun.csv")
    print("Reruns:", rerun_stats)


if __name__ == "__main__":
    main()
