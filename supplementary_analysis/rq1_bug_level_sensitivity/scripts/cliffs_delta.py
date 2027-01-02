#!/usr/bin/env python3
"""Compare AssertMate with four baselines at the bug level using two-sided
Wilcoxon signed-rank tests with Pratt's treatment of zero differences.

The reported effect size is Cliff's delta.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import os
import sys
from collections import Counter
from types import SimpleNamespace
from typing import List

import numpy as np
from scipy.stats import rankdata, wilcoxon

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_bls():
    spec = importlib.util.spec_from_file_location(
        "bls", os.path.join(HERE, "bug_level_sensitivity.py")
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["bls"] = module
    spec.loader.exec_module(module)
    return module


bls = _load_bls()

BASELINES = ("EditAS", "RetriGen", "TOGLL", "ChatAssert")
METHOD_FILES = {
    "ChatAssert": "ChatAssert.jsonl",        # BaselineRAGGenerator Qwen32B
    "ChatAssert-proper": "ChatAssert-proper.jsonl",
    "EditAS": "EditAS.jsonl",
    "RetriGen": "RetriGen.jsonl",
    "TOGLL": "TOGLL.jsonl",
}


def _clean(diff: np.ndarray) -> np.ndarray:
    """Round away 1e-17 matrix residuals so mathematical ties stay ties."""
    return np.round(np.asarray(diff, dtype=float), 12)


def cliffs_delta(x: np.ndarray, y: np.ndarray) -> float:
    """Cliff's delta effect size computed over the aligned outcomes."""
    diff = _clean(x - y)
    wins = int((diff > 0).sum())
    losses = int((diff < 0).sum())
    ties = int((diff == 0).sum())
    return (wins - losses) / (wins + ties + losses)


def effect_label(delta: float) -> str:
    """Romano et al. thresholds."""
    magnitude = abs(delta)
    if magnitude < 0.147:
        return "negligible"
    if magnitude < 0.330:
        return "small"
    if magnitude < 0.474:
        return "medium"
    return "large"


def wilcoxon_summary(x: np.ndarray, y: np.ndarray) -> dict:
    diff = _clean(x - y)
    nz = diff[diff != 0]
    out = {
        "n_units": int(len(diff)),
        "n_nonzero": int(len(nz)),
        "wins": int((diff > 0).sum()),
        "ties": int((diff == 0).sum()),
        "losses": int((diff < 0).sum()),
        "p_wilcoxon": float("nan"),
        "rank_biserial": float("nan"),
    }
    if len(nz):
        out["p_wilcoxon"] = float(
            wilcoxon(diff, zero_method="pratt", correction=False,
                     alternative="two-sided").pvalue
        )
        ranks = rankdata(np.abs(diff))
        wp = float(ranks[diff > 0].sum())
        wm = float(ranks[diff < 0].sum())
        out["rank_biserial"] = (wp - wm) / (wp + wm)
    return out


def bug_comparisons(rows):
    index = {(r["comparator"], r["metric"], r["scope"], r["source"]): r for r in rows}
    table = []
    for name in BASELINES:
        for metric in ("CSR", "PR", "BDR"):
            scope = "bug_valid_112" if metric == "BDR" else "valid_101"
            source = "existing5" if (name, metric) == ("ChatAssert", "BDR") else "rerun"
            key = name, metric, scope, source
            if key not in index:
                raise ValueError(f"Missing bug-level comparison for {key}")
            table.append(index[key])
    return table


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=bls.DEFAULT_REPO_ROOT)
    parser.add_argument(
        "--per-instance-dir",
        default=os.path.join(bls.DEFAULT_REPO_ROOT, "results", "rq1_effectiveness", "per_instance"),
    )
    parser.add_argument(
        "--out-dir",
        default=bls.DEFAULT_OUTPUT / "cliffs_delta",
    )
    parser.add_argument(
        "--all-comparisons", action="store_true",
        help="Include the additional assertion-level comparisons, scopes and baseline variants",
    )
    args = parser.parse_args()

    dataset_args = SimpleNamespace(
        repo_root=args.repo_root,
        runs="1,2,3,4,5",
        bug_mapping=bls.DEFAULT_BUG_MAPPING,
        executor=bls.DEFAULT_EXECUTOR,
        n_boot=20000,
        seed=20261124,
        baseline_dir=os.path.join(args.repo_root, "results", "rq1_effectiveness", "baseline_summaries"),
    )
    dataset = bls.build_dataset(dataset_args)
    ours = dataset.methods["AssertMate (TECH)"]
    valid_set = set(dataset.all_valid_bugs)
    valid_ids = [
        i for i in dataset.instance_ids if dataset.id_to_bug[i] in valid_set
    ]
    valid_id_set = set(valid_ids)
    valid_bugs = dataset.valid_present
    all_bugs = dataset.bug_names

    rows: List[dict] = []

    def add_row(unit: str, scope: str, comparator: str, metric: str,
                source: str, x: np.ndarray, y: np.ndarray) -> None:
        stat = wilcoxon_summary(x, y)
        delta = cliffs_delta(x, y)
        rows.append({
            "unit": unit,
            "scope": scope,
            "comparator": comparator,
            "metric": metric,
            "source": source,
            "n_units": stat["n_units"],
            "n_nonzero": stat["n_nonzero"],
            "cliffs_delta": delta,
            "p_wilcoxon": stat["p_wilcoxon"],
            "rank_biserial": stat["rank_biserial"],
            "wins": stat["wins"],
            "ties": stat["ties"],
            "losses": stat["losses"],
            "cliffs_delta_effect": effect_label(delta),
        })

    # ------------------------------------------------------------------
    # (a) Main RQ1 units: assertion candidate for CSR/PR, bug for BDR
    # ------------------------------------------------------------------
    # Ours per-candidate / per-bug outcomes averaged over five runs.
    ours_assertion = {}
    for metric in ("CSR", "PR"):
        per_run = [
            bls.metric_instance_outcomes(dataset, ours, metric, run)
            for run in dataset.runs
        ]
        ours_assertion[metric] = np.mean(per_run, axis=0)  # over instances
    ours_bdr_bug = bls.metric_matrices(
        dataset, ours, "BDR", dataset.all_valid_bugs
    ).mean(axis=0)

    reruns = {
        method: bls.read_rerun_rows(os.path.join(args.per_instance_dir, filename), dataset)
        for method, filename in METHOD_FILES.items()
        if method in BASELINES or args.all_comparisons
    }
    for name, rerun_rows in reruns.items():
        rerun_by_id = {int(r["id"]): r for r in rerun_rows}

        # CSR/PR: baseline per-candidate outcome from the deterministic rerun.
        for metric, field in (("CSR", "compiled"), ("PR", "passed")):
            for scope, ids in (("assertion_all_646", dataset.instance_ids),
                               ("assertion_valid_101", valid_ids)):
                base = np.array([
                    1.0 if int(rerun_by_id[i].get(field) or 0) else 0.0
                    for i in ids
                ])
                # align ours to the same ids
                lookup = {
                    instance_id: value
                    for instance_id, value in zip(dataset.instance_ids,
                                                  ours_assertion[metric])
                }
                ours_vec = np.array([lookup[i] for i in ids])
                add_row("assertion", scope, name, metric, "rerun",
                        ours_vec, base)

        # BDR: per-bug detection, ours 5-run average vs baseline rerun.
        base_detected = {
            r["bug"] for r in rerun_rows
            if int(r.get("passed") or 0) and int(r.get("buggy_failed") or 0)
        }
        for scope, bugs in (("bug_valid_112", dataset.all_valid_bugs),
                            ("bug_present_101", valid_bugs)):
            y = np.array([1.0 if b in base_detected else 0.0 for b in bugs])
            # ours_bdr_bug is aligned to all_valid_bugs
            ours_map = {
                b: v for b, v in zip(dataset.all_valid_bugs, ours_bdr_bug)
            }
            x = np.array([ours_map[b] for b in bugs])
            add_row("bug", scope, name, "BDR", "rerun", x, y)

        # For PR/BDR also use the existing five-run artifacts (same protocol
        # as RQ1: outcomes averaged over five repetitions).
        old = dataset.methods.get(name)
        if old is not None and old.bdr_evaluated:
            for metric in ("PR", "BDR"):
                if metric == "PR":
                    # per-candidate average over runs
                    per_run = [
                        bls.metric_instance_outcomes(dataset, old, "PR", run)
                        for run in dataset.runs
                    ]
                    base = np.mean(per_run, axis=0)
                    # align ours (already aligned to dataset.instance_ids)
                    for scope, idx in (
                        ("assertion_all_646",
                         np.arange(len(dataset.instance_ids))),
                        ("assertion_valid_101",
                         np.array([k for k, i in enumerate(dataset.instance_ids)
                                   if i in valid_id_set])),
                    ):
                        add_row("assertion", scope, name, metric, "existing5",
                                ours_assertion["PR"][idx], base[idx])
                else:
                    base = bls.metric_matrices(
                        dataset, old, "BDR", dataset.all_valid_bugs
                    ).mean(axis=0)
                    add_row("bug", "bug_valid_112", name, "BDR", "existing5",
                            ours_bdr_bug, base)

    # ------------------------------------------------------------------
    # (b) Bug-level sensitivity: all metrics grouped by bug
    # ------------------------------------------------------------------
    for metric in ("CSR", "PR", "BDR"):
        bugs = dataset.all_valid_bugs if metric == "BDR" else all_bugs
        ours_mat = bls.metric_matrices(dataset, ours, metric, bugs)
        for name, rerun_rows in reruns.items():
            # build per-bug rates from rerun rows
            counts = Counter()
            successes = Counter()
            detected = set()
            for r in rerun_rows:
                bug = r["bug"]
                counts[bug] += 1
                if metric == "BDR":
                    if int(r.get("passed") or 0) and int(r.get("buggy_failed") or 0):
                        detected.add(bug)
                else:
                    field = "compiled" if metric == "CSR" else "passed"
                    if int(r.get(field) or 0):
                        successes[bug] += 1
            x = ours_mat.mean(axis=0)
            if metric == "BDR":
                y = np.array([1.0 if b in detected else 0.0 for b in bugs])
            else:
                y = np.array([
                    successes[b] / counts[b] if counts[b] else 0.0
                    for b in bugs
                ])
            if metric == "BDR":
                scopes = [
                    ("valid_112", np.arange(len(dataset.all_valid_bugs))),
                    ("present_101", np.array([
                        dataset.all_valid_bugs.index(b) for b in valid_bugs
                    ])),
                ]
            else:
                scopes = [
                    ("all_163", np.arange(len(all_bugs))),
                    ("valid_101", np.array([
                        all_bugs.index(b) for b in valid_bugs
                    ])),
                ]
            for scope, scope_idx in scopes:
                add_row("bug_sensitivity", scope, name, metric, "rerun",
                        x[scope_idx], y[scope_idx])

    table = bug_comparisons(rows)
    if not args.all_comparisons:
        rows = table

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------
    os.makedirs(args.out_dir, exist_ok=True)
    out_csv = os.path.join(args.out_dir, "cliffs_delta.csv")
    fields = ["comparator", "metric", "unit", "scope", "source", "n_units",
              "p_wilcoxon", "wins", "ties", "losses",
              "n_nonzero", "cliffs_delta"]
    if args.all_comparisons:
        fields.extend(["cliffs_delta_effect", "rank_biserial"])
    with open(out_csv, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows({k: row[k] for k in fields} for row in rows)

    print(f"Wrote {out_csv}")


if __name__ == "__main__":
    main()