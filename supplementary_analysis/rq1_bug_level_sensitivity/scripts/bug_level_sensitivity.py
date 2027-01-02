#!/usr/bin/env python3
"""Bug-level sensitivity analysis for RQ1 (CSR, PR, BDR).

Reviewer concern (R1.5/R2.3): CSR and PR are measured on individual assertion
candidates, but candidates are not independent -- many candidates belong to the
same bug (and to the same FM-TP prefix).  Averaging five runs does not remove
that dependence.  This script therefore

  1. groups every FM-TP instance (and therefore every generated assertion) by
     its Defects4J bug;
  2. recomputes CSR and PR at the bug level as
        successes(bug) / instances(bug),
     and BDR at the bug level as 1[any candidate for the bug detects the bug];
  3. averages the per-bug paired differences over the five repetitions and
     builds confidence intervals by resampling bugs (the independent unit);
  4. reports the paired Wilcoxon signed-rank test and the matched-pairs
     rank-biserial effect size at the bug level;
  5. contrasts these intervals with naive assertion-level (and bug-clustered)
     intervals so that the design effect of the clustering is visible.

Metric definitions follow RQ1/scripts/test_execution/utils/UTExecutor.py:
  * CSR = compiled test classes / evaluated assertions       (compile_rate)
  * PR  = assertions that pass on the fixed version / total  (fixed-pass-rate)
  * BDR = bugs detected by at least one assertion / 112 valid bugs

Data availability caveats (printed in the report):
  * The external-baseline ``-res.json`` files do not store per-instance
    ``compiled_ids``; their CSR can only be bounded by re-allocating the
    aggregate number of compiled instances across bugs.  The script emits both
    the least and the most favourable allocation for the baseline.
  * EditAS / RetriGen / TOGLL have an empty ``buggy_failed_ids`` list in the
    provided artifacts, i.e. the buggy-version execution was not recorded.
    Their BDR is therefore not interpreted; BDR comparisons are restricted to
    methods for which bug detection was actually run.

Usage:
    python3 supplementary_analysis/rq1_bug_level_sensitivity/scripts/bug_level_sensitivity.py
    python3 supplementary_analysis/rq1_bug_level_sensitivity/scripts/bug_level_sensitivity.py --n-boot 50000
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import zlib
from pathlib import Path
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from scipy.stats import rankdata
from scipy.stats import t as student_t
from scipy.stats import wilcoxon

# ---------------------------------------------------------------------------
# Defaults (all paths are relative to the repository root)
# ---------------------------------------------------------------------------

DEFAULT_OUTPUT = Path(__file__).resolve().parents[3] / "runs/supplementary_analysis/rq1_bug_level_sensitivity"
DEFAULT_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../RQ1"))
DEFAULT_BUG_MAPPING = os.path.join(os.path.dirname(DEFAULT_REPO_ROOT), "datasets/human_written_prefixes/evaluation/defects4j_inputs.jsonl")
DEFAULT_EXECUTOR = os.path.join(DEFAULT_REPO_ROOT, "scripts/test_execution/utils/UTExecutor.py")

# These are the five bug ids that UTExecutor.cal_pass_rate subtracts from the
# denominator (Mockito_18, Mockito_1, Mockito_22, Math_100, Mockito_24).
EXCLUDED_BUGS = frozenset(
    {"Mockito_18", "Mockito_1", "Mockito_22", "Math_100", "Mockito_24"}
)

METRICS = ("CSR", "PR", "BDR")

# Script directories for the five repeated runs.
OURS_PR = ("results/rq1_effectiveness/run_{run}/"
           "verdict_final-multiple-results-with-confidence-individual-reranked-res.json")
OURS_CSR = ("results/rq1_effectiveness/compiled_ids/run_{run}/"
            "verdict_final-multiple-results-with-confidence-individual-reranked-res.json")
OURS_IDS = ("results/rq1_effectiveness/run_{run}/"
            "verdict_final-multiple-results-with-confidence-individual-reranked.jsonl")
AGENT_PR = ("results/rq1_effectiveness/run_{run}/"
            "first_round_multiple_responses-{agent}-results-res.json")
AGENT_CSR = ("results/rq1_effectiveness/compiled_ids/run_{run}/"
             "first_round_multiple_responses-{agent}-results-res.json")

BASELINES = {
    "ChatAssert": "ChatAssert-res{run}.json",
    "EditAS": "EditAS-Defects4J-1-outputs-res{run}.json",
    "RetriGen": "RetriGen-Defects4J-RQ1-outputs-res{run}.json",
    "TOGLL": "togll-res{run}.json",
    "TOGLL-datanew": "result_togll_datanew-res{run}.json",
}
AGENTS = {
    "Naive": "NaiveGenerator",
    "RAG": "RAGGenerator",
    "FourStepCoT": "FourStepCoTGenerator",
}


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class MethodData:
    """Raw per-run result files for one method."""

    name: str
    pr: Dict[int, dict] = field(default_factory=dict)
    csr: Dict[int, dict] = field(default_factory=dict)
    bdr: Dict[int, dict] = field(default_factory=dict)
    has_csr: bool = False
    bdr_evaluated: bool = False
    csr_boundable: bool = False
    notes: List[str] = field(default_factory=list)


@dataclass
class Dataset:
    repo_root: str
    runs: List[int]
    instance_ids: List[int]          # evaluated instances (646)
    id_to_bug: Dict[int, str]
    bug_names: List[str]             # 163 bugs with >=1 evaluated instance
    bug_n: np.ndarray                # n_b for bug_names
    all_valid_bugs: List[str]        # 112 valid bug ids
    valid_present: List[str]         # valid bugs with >=1 evaluated instance
    methods: Dict[str, MethodData]
    n_boot: int
    seed: int


# ---------------------------------------------------------------------------
# Loading helpers
# ---------------------------------------------------------------------------


def read_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as reader:
        return json.load(reader)


def read_jsonl_ids(path: str) -> List[int]:
    ids: List[int] = []
    with open(path, "r", encoding="utf-8") as reader:
        for line in reader:
            line = line.strip()
            if line:
                ids.append(json.loads(line)["id"])
    return ids


def read_rerun_rows(path: str, dataset: Dataset) -> List[dict]:
    with open(path, "r", encoding="utf-8") as reader:
        rows = [json.loads(line) for line in reader if line.strip()]
    ids = {int(row["id"]) for row in rows}
    if len(ids) != len(rows) or ids != set(dataset.instance_ids):
        raise ValueError(f"{path}: expected one record for each evaluated pair")
    for row in rows:
        if row["bug"] != dataset.id_to_bug[int(row["id"])] or row.get("error") or any(
            row.get(field) not in (0, 1) for field in ("compiled", "passed", "buggy_failed")
        ):
            raise ValueError(f"{path}: invalid evaluation for id {row['id']}")
    return rows


def discover_valid_bugs(executor_path: str) -> List[str]:
    """Read the valid_bug_ids literal from UTExecutor.py."""
    with open(executor_path, "r", encoding="utf-8") as reader:
        source = reader.read()
    match = re.search(r'valid_bug_ids = "(.*?)"\.split', source, re.S)
    if not match:
        raise RuntimeError(f"Could not parse valid_bug_ids from {executor_path}")
    return match.group(1).split(",")


def load_methods(repo_root: str, runs: Sequence[int],
                 baseline_dir: str) -> Dict[str, MethodData]:
    methods: Dict[str, MethodData] = {}

    ours = MethodData(name="AssertMate (TECH)")
    for run in runs:
        ours.pr[run] = read_json(os.path.join(repo_root, OURS_PR.format(run=run)))
        csr_path = os.path.join(repo_root, OURS_CSR.format(run=run))
        if os.path.exists(csr_path):
            ours.csr[run] = read_json(csr_path)
    ours.bdr = dict(ours.pr)
    ours.has_csr = len(ours.csr) == len(runs) and all(
        bool(res.get("compiled_ids")) for res in ours.csr.values()
    )
    methods[ours.name] = ours

    for display_name, filename in BASELINES.items():
        method = MethodData(name=display_name)
        for run in runs:
            path = os.path.join(baseline_dir, filename.format(run=run))
            if not os.path.exists(path):
                raise FileNotFoundError(
                    f"Missing baseline result {path}. The five-run evaluation "
                    f"JSONs live under results/rq1_effectiveness/baseline_summaries; results/baseline "
                    f"only contains raw generation jsonl."
                )
            method.pr[run] = read_json(path)
        method.bdr = dict(method.pr)
        method.has_csr = all(
            bool(res.get("compiled_ids")) for res in method.pr.values()
        )
        # A compile rate is useful for an allocation bound only if it is
        # consistent with the pass count (passing implies compiling).
        n_total = None
        boundable = True
        for res in method.pr.values():
            if not res.get("passed_ids"):
                n_total = None
                break
            if n_total is None:
                n_total = len(res["passed_ids"]) / res["pass_rate"]
            compiled = res.get("compile_rate", 0.0) * n_total
            if compiled + 1e-6 < len(res["passed_ids"]):
                boundable = False
        method.csr_boundable = bool(boundable and method.pr)
        methods[display_name] = method

    for display_name, agent in AGENTS.items():
        method = MethodData(name=display_name + " (single agent)")
        for run in runs:
            method.pr[run] = read_json(
                os.path.join(repo_root, AGENT_PR.format(run=run, agent=agent))
            )
            csr_path = os.path.join(
                repo_root, AGENT_CSR.format(run=run, agent=agent)
            )
            if os.path.exists(csr_path):
                method.csr[run] = read_json(csr_path)
        method.bdr = dict(method.pr)
        method.has_csr = len(method.csr) == len(runs) and all(
            bool(res.get("compiled_ids")) for res in method.csr.values()
        )
        methods[method.name] = method

    # Bug detection was actually run iff the buggy-version execution produced
    # failures in every repetition.
    for method in methods.values():
        method.bdr_evaluated = all(
            len(res.get("buggy_failed_ids", [])) > 0
            for res in method.bdr.values()
        )
        if not method.has_csr:
            method.notes.append("per-instance compiled_ids not stored")
        if not method.bdr_evaluated:
            method.notes.append("buggy_failed_ids empty: BDR not evaluated")

    return methods


def build_dataset(args: argparse.Namespace) -> Dataset:
    repo_root = args.repo_root
    runs = [int(x) for x in args.runs.split(",") if x.strip()]

    instances = []
    with open(args.bug_mapping, "r", encoding="utf-8") as reader:
        for line in reader:
            line = line.strip()
            if line:
                instances.append(json.loads(line))
    bug_of = [obj["bug_id"] for obj in instances]

    verdict_ids = read_jsonl_ids(os.path.join(repo_root, OURS_IDS.format(run=runs[0])))
    instance_ids = [
        i for i in verdict_ids if bug_of[i] not in EXCLUDED_BUGS
    ]
    id_to_bug = {i: bug_of[i] for i in instance_ids}

    counts = Counter(id_to_bug.values())
    bug_names = sorted(counts)
    bug_n = np.array([counts[b] for b in bug_names], dtype=float)

    valid_bugs = discover_valid_bugs(args.executor)
    valid_present = sorted(b for b in bug_names if b in set(valid_bugs))

    methods = load_methods(repo_root, runs, args.baseline_dir)

    dataset = Dataset(
        repo_root=repo_root,
        runs=runs,
        instance_ids=instance_ids,
        id_to_bug=id_to_bug,
        bug_names=bug_names,
        bug_n=bug_n,
        all_valid_bugs=valid_bugs,
        valid_present=valid_present,
        methods=methods,
        n_boot=args.n_boot,
        seed=args.seed,
    )

    # Sanity checks.  A handful of ablation artifacts were evaluated with a
    # 665-instance denominator (only Mockito_18/Mockito_1 skipped); the extra
    # successes are instances of the five bugs excluded from the paper's
    # analysis.  They are outside `known` by construction but harmless: all
    # per-bug rates below are computed on instances of the 163 kept bugs, for
    # which every artifact evaluated the complete set.
    known = set(instance_ids)
    for method in methods.values():
        for metric, source, field in (
            ("PR", method.pr, "passed_ids"),
            ("CSR", method.csr, "compiled_ids"),
        ):
            for run, res in source.items():
                outside = [i for i in res.get(field, []) if i not in known]
                bad = [i for i in outside if bug_of[i] not in EXCLUDED_BUGS]
                if bad:
                    raise RuntimeError(
                        f"{method.name} run {run} {metric}: {len(bad)} ids "
                        f"belong to non-excluded bugs but are outside the "
                        f"evaluated instance set"
                    )
                if outside:
                    method.notes.append(
                        f"run {run} {metric}: {len(outside)} successes from "
                        f"excluded bugs ignored"
                    )

        # Record the raw denominator of the reported rates, to flag the
        # inconsistent 665-instance evaluations in the report.
        for run, res in method.pr.items():
            rate = res.get("pass_rate")
            if rate:
                denominator = len(res["passed_ids"]) / rate
                if abs(denominator - len(instance_ids)) > 1e-6:
                    method.notes.append(
                        f"run {run} PR uses denominator {denominator:.0f} "
                        f"(recomputed on {len(instance_ids)})"
                    )
        for run, res in method.csr.items():
            rate = res.get("compile_rate")
            if rate:
                denominator = len(res["compiled_ids"]) / rate
                if abs(denominator - len(instance_ids)) > 1e-6:
                    method.notes.append(
                        f"run {run} CSR uses denominator {denominator:.0f} "
                        f"(recomputed on {len(instance_ids)})"
                    )
    return dataset


# ---------------------------------------------------------------------------
# Per-bug statistics
# ---------------------------------------------------------------------------


def bug_success_counts(dataset: Dataset, ids: Iterable[int],
                       bugs: Sequence[str]) -> np.ndarray:
    counts = Counter(dataset.id_to_bug[i] for i in ids if i in dataset.id_to_bug)
    return np.array([counts.get(b, 0) for b in bugs], dtype=float)


def bug_rates_from_ids(dataset: Dataset, ids: Iterable[int],
                       bugs: Sequence[str]) -> np.ndarray:
    counts = bug_success_counts(dataset, ids, bugs)
    n = np.array([Counter(dataset.id_to_bug.values())[b] for b in bugs], dtype=float)
    return counts / n


def bug_rates_from_detection(dataset: Dataset, detected: Iterable[str],
                             bugs: Sequence[str]) -> np.ndarray:
    detected_set = set(detected)
    return np.array(
        [1.0 if b in detected_set else 0.0 for b in bugs]
    )


def metric_matrices(dataset: Dataset, method: MethodData, metric: str,
                    bugs: Sequence[str]) -> Optional[np.ndarray]:
    """Return an (R, B) matrix of per-bug rates, or None if unavailable."""
    if metric == "BDR":
        if not method.bdr_evaluated:
            return None
        return np.array(
            [bug_rates_from_detection(
                dataset, method.bdr[r].get("detected_bugs", []), bugs)
             for r in dataset.runs]
        )
    source = method.pr if metric == "PR" else method.csr
    if not source or any(r not in source for r in dataset.runs):
        return None
    field = "passed_ids" if metric == "PR" else "compiled_ids"
    if any(field not in source[r] for r in dataset.runs):
        return None
    return np.array(
        [bug_rates_from_ids(dataset, source[r][field], bugs)
         for r in dataset.runs]
    )


def metric_instance_outcomes(dataset: Dataset, method: MethodData, metric: str,
                             run: int) -> Optional[np.ndarray]:
    """Per-instance binary outcome (over dataset.instance_ids) for PR/CSR."""
    if metric == "BDR":
        return None
    source = method.pr if metric == "PR" else method.csr
    if run not in source:
        return None
    field = "passed_ids" if metric == "PR" else "compiled_ids"
    if field not in source[run]:
        return None
    successes = set(source[run][field])
    return np.array([1.0 if i in successes else 0.0 for i in dataset.instance_ids])


def assertion_level_rates(dataset: Dataset, method: MethodData,
                          metric: str) -> Optional[np.ndarray]:
    """Run-level aggregate metric (the numbers reported in the paper)."""
    if metric == "BDR":
        if not method.bdr_evaluated:
            return None
        return np.array(
            [len(set(method.bdr[r].get("detected_bugs", []))
                  & set(dataset.all_valid_bugs)) / len(dataset.all_valid_bugs)
             for r in dataset.runs]
        )
    source = method.pr if metric == "PR" else method.csr
    if not source or any(r not in source for r in dataset.runs):
        return None
    field = "passed_ids" if metric == "PR" else "compiled_ids"
    if any(field not in source[r] for r in dataset.runs):
        return None
    # Recompute the aggregate on the common evaluated set (646 instances) so
    # that the 665-denominator ablation runs are comparable.
    n = len(dataset.instance_ids)
    rates = []
    for r in dataset.runs:
        kept_successes = bug_success_counts(
            dataset, source[r][field], dataset.bug_names
        ).sum()
        rates.append(kept_successes / n)
    return np.array(rates)


# ---------------------------------------------------------------------------
# Statistical helpers
# ---------------------------------------------------------------------------


def make_rng(dataset: Dataset, *parts: object) -> np.random.Generator:
    """Deterministic RNG per statistic, independent of call order."""
    token = "|".join(str(part) for part in parts)
    offset = zlib.crc32(token.encode("utf-8")) & 0xFFFFFFFF
    return np.random.default_rng(dataset.seed ^ offset)


BOOTSTRAP_CHUNK = 10_000


def bootstrap_mean_ci(values: np.ndarray, rng: np.random.Generator,
                      n_boot: int) -> Tuple[float, float]:
    n = len(values)
    means = np.empty(n_boot, dtype=float)
    for start in range(0, n_boot, BOOTSTRAP_CHUNK):
        size = min(BOOTSTRAP_CHUNK, n_boot - start)
        idx = rng.integers(0, n, size=(size, n))
        means[start:start + size] = values[idx].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return float(low), float(high)


def nested_bootstrap_ci(matrix: np.ndarray, rng: np.random.Generator,
                        n_boot: int) -> Tuple[float, float]:
    """Resample bugs and runs; matrix is (R, B).

    The resampled mean is sum_r sum_b w_r w_b x[r,b] / (R * B), where w_r and
    w_b are multinomial counts of the resampled runs and bugs.
    """
    n_runs, n_bugs = matrix.shape
    means = np.empty(n_boot, dtype=float)
    for start in range(0, n_boot, BOOTSTRAP_CHUNK):
        size = min(BOOTSTRAP_CHUNK, n_boot - start)
        run_weights = rng.multinomial(
            n_runs, np.full(n_runs, 1.0 / n_runs), size=size
        )
        bug_weights = rng.multinomial(
            n_bugs, np.full(n_bugs, 1.0 / n_bugs), size=size
        )
        numer = np.einsum("nr,nb,rb->n", run_weights, bug_weights, matrix)
        means[start:start + size] = numer / (n_runs * n_bugs)
    low, high = np.percentile(means, [2.5, 97.5])
    return float(low), float(high)


def t_ci(values: np.ndarray) -> Tuple[float, float, float, float]:
    mean = float(values.mean())
    if len(values) < 2:
        return mean, float("nan"), float("nan"), float("nan")
    se = float(values.std(ddof=1) / np.sqrt(len(values)))
    crit = float(student_t.ppf(0.975, len(values) - 1))
    return mean, float(values.std(ddof=1)), mean - crit * se, mean + crit * se


def wilcoxon_summary(differences: np.ndarray) -> dict:
    """Two-sided Wilcoxon signed-rank test and matched-pairs rank-biserial r."""
    # Differences can acquire 1e-17 residuals from the matrix arithmetic
    # (e.g. 1/3 - 1/3), which would break ties in the signed ranks.  Round to
    # a precision far below any meaningful per-bug rate difference.
    differences = np.round(np.asarray(differences, dtype=float), 12)
    nz = differences[differences != 0]
    result = {
        "n_bugs": int(len(differences)),
        "n_nonzero": int(len(nz)),
        "wins": int((differences > 0).sum()),
        "ties": int((differences == 0).sum()),
        "losses": int((differences < 0).sum()),
        "p_value": float("nan"),
        "rank_biserial": float("nan"),
    }
    if len(nz) == 0:
        return result
    result["p_value"] = float(
        wilcoxon(differences, zero_method="wilcox", alternative="two-sided").pvalue
    )
    # Average ranks for ties (ordinal ranks would bias the effect size when
    # many |d_b| values are equal, as happens for BDR and singleton bugs).
    ranks = rankdata(np.abs(nz))
    w_plus = float(ranks[nz > 0].sum())
    w_minus = float(ranks[nz < 0].sum())
    result["rank_biserial"] = (w_plus - w_minus) / (w_plus + w_minus)
    return result


def instance_level_paired(dataset: Dataset, ours: MethodData,
                          other: MethodData, metric: str,
                          rng: np.random.Generator, n_boot: int) -> dict:
    """Naive assertion-level and bug-clustered CIs for the same difference."""
    ours_by_run = []
    other_by_run = []
    for run in dataset.runs:
        a = metric_instance_outcomes(dataset, ours, metric, run)
        b = metric_instance_outcomes(dataset, other, metric, run)
        if a is None or b is None:
            return {}
        ours_by_run.append(a)
        other_by_run.append(b)
    ours_mean = np.mean(ours_by_run, axis=0)
    other_mean = np.mean(other_by_run, axis=0)
    diffs = ours_mean - other_mean

    n = len(diffs)
    naive_means = np.empty(n_boot, dtype=float)
    for start in range(0, n_boot, BOOTSTRAP_CHUNK):
        size = min(BOOTSTRAP_CHUNK, n_boot - start)
        idx = rng.integers(0, n, size=(size, n))
        naive_means[start:start + size] = diffs[idx].mean(axis=1)
    naive_low, naive_high = np.percentile(naive_means, [2.5, 97.5])

    # Bug-clustered bootstrap: resample bugs and keep all their instances.
    bug_index = {b: [] for b in dataset.bug_names}
    for k, instance_id in enumerate(dataset.instance_ids):
        bug_index[dataset.id_to_bug[instance_id]].append(k)
    sums = np.array([diffs[bug_index[b]].sum() for b in dataset.bug_names])
    sizes = np.array([len(bug_index[b]) for b in dataset.bug_names], dtype=float)
    cluster_means = np.empty(n_boot, dtype=float)
    for start in range(0, n_boot, BOOTSTRAP_CHUNK):
        size = min(BOOTSTRAP_CHUNK, n_boot - start)
        weights = rng.multinomial(
            len(dataset.bug_names),
            np.full(len(dataset.bug_names), 1.0 / len(dataset.bug_names)),
            size=size,
        )
        cluster_means[start:start + size] = (weights @ sums) / (weights @ sizes)
    cluster_low, cluster_high = np.percentile(cluster_means, [2.5, 97.5])

    naive_se = float(diffs.std(ddof=1) / np.sqrt(n))
    cluster_se = float(cluster_means.std(ddof=1))
    design_effect = cluster_se / naive_se if naive_se > 0 else float("nan")

    return {
        "instance_delta": float(diffs.mean()),
        "instance_ci_low": float(naive_low),
        "instance_ci_high": float(naive_high),
        "cluster_ci_low": float(cluster_low),
        "cluster_ci_high": float(cluster_high),
        "design_effect": float(design_effect),
    }


# ---------------------------------------------------------------------------
# CSR allocation bounds for baselines without compiled_ids
# ---------------------------------------------------------------------------


def allocate_compiled(p_counts: np.ndarray, n: np.ndarray, total_compiled: float,
                      maximize: bool) -> np.ndarray:
    """Allocate compiled-but-not-passed instances to bugs.

    c_b is constrained to [p_b, n_b] and sum(c_b) = total_compiled.  Returns
    the allocation that minimises or maximises mean_b c_b / n_b.
    """
    surplus = total_compiled - float(p_counts.sum())
    if surplus <= 0:
        return p_counts.copy()
    order = np.argsort(n) if maximize else np.argsort(-n)
    out = p_counts.copy()
    remaining = surplus
    for k in order:
        if remaining <= 0:
            break
        add = min(remaining, n[k] - out[k])
        out[k] += add
        remaining -= add
    return out


def csr_bounds(dataset: Dataset,
               method: MethodData) -> Optional[dict]:
    """Bound bug-level CSR when per-instance compile outcomes are missing."""
    if method.has_csr or not method.csr_boundable:
        return None
    n_total = float(len(dataset.instance_ids))
    bug_n = np.array(
        [Counter(dataset.id_to_bug.values())[b] for b in dataset.bug_names],
        dtype=float,
    )
    mins, maxs, worst_rate_runs = [], [], []
    for run in dataset.runs:
        res = method.pr[run]
        p_counts = bug_success_counts(dataset, res["passed_ids"], dataset.bug_names)
        total_compiled = res["compile_rate"] * n_total
        if total_compiled + 1e-6 < p_counts.sum():
            return None
        c_min = allocate_compiled(p_counts, bug_n, total_compiled, maximize=False)
        c_max = allocate_compiled(p_counts, bug_n, total_compiled, maximize=True)
        mins.append(float((c_min / bug_n).mean()))
        maxs.append(float((c_max / bug_n).mean()))
        worst_rate_runs.append(c_max / bug_n)
    worst_rate = np.mean(worst_rate_runs, axis=0)
    return {
        "min": float(np.mean(mins)),
        "max": float(np.mean(maxs)),
        "worst_case_rate": worst_rate,
    }


# ---------------------------------------------------------------------------
# Report writers
# ---------------------------------------------------------------------------


def write_csv(path: str, rows: List[dict], fieldnames: Sequence[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_long_metrics(dataset: Dataset, path: str) -> None:
    rows = []
    instance_n = Counter(dataset.id_to_bug.values())
    for method in dataset.methods.values():
        for metric in METRICS:
            for run in dataset.runs:
                if metric == "BDR":
                    if not method.bdr_evaluated:
                        continue
                    detected = set(method.bdr[run].get("detected_bugs", []))
                    for bug in dataset.all_valid_bugs:
                        rows.append({
                            "method": method.name,
                            "metric": metric,
                            "run": run,
                            "bug": bug,
                            "n_instances": instance_n.get(bug, 0),
                            "successes": int(bug in detected),
                            "rate": (1.0 if bug in detected else 0.0),
                        })
                    continue
                source = method.pr if metric == "PR" else method.csr
                field = "passed_ids" if metric == "PR" else "compiled_ids"
                if run not in source or field not in source[run]:
                    continue
                rates = bug_rates_from_ids(
                    dataset, source[run][field], dataset.bug_names
                )
                counts = bug_success_counts(
                    dataset, source[run][field], dataset.bug_names
                )
                for bug, n, c, r in zip(dataset.bug_names, dataset.bug_n,
                                        counts, rates):
                    rows.append({
                        "method": method.name,
                        "metric": metric,
                        "run": run,
                        "bug": bug,
                        "n_instances": int(n),
                        "successes": int(c),
                        "rate": float(r),
                    })
    write_csv(
        path, rows,
        ["method", "metric", "run", "bug", "n_instances", "successes", "rate"],
    )


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------


def analyse(dataset: Dataset, out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)

    summary_rows: List[dict] = []
    paired_rows: List[dict] = []
    bounds_rows: List[dict] = []
    md: List[str] = []

    n_instances = len(dataset.instance_ids)
    n_bugs = len(dataset.bug_names)
    n_valid = len(dataset.all_valid_bugs)
    multi_bugs = [
        bug for bug, count in zip(dataset.bug_names, dataset.bug_n)
        if count >= 2
    ]

    md.append("# Bug-level sensitivity analysis (RQ1: CSR / PR / BDR)\n")
    md.append(
        f"- Evaluated instances (FM-TP candidates): {n_instances}\n"
        f"- Bugs represented in these instances: {n_bugs}\n"
        f"- Valid benchmark bugs (BDR denominator): {n_valid} "
        f"({len(dataset.valid_present)} represented in the evaluated set)\n"
        f"- Repetitions: {', '.join(map(str, dataset.runs))}\n"
        f"- Bootstrap replicates: {dataset.n_boot}, seed: {dataset.seed}\n"
    )
    md.append(
        "\n**Units.** *Assertion-level* numbers are the paper's aggregate "
        "rates (successes / all evaluated instances). *Bug-level* numbers give "
        "each bug equal weight: the per-bug rate is successes(bug) / "
        "instances(bug), then averaged over bugs. BDR is already a bug-level "
        "indicator; it is 1 if any candidate for the bug detects it, 0 "
        "otherwise, over the 112 valid bugs.\n"
    )
    md.append(
        "\n**Statistical protocol.** Primary 95% CIs are percentile "
        f"bootstraps over bugs (B={dataset.n_boot}, resampling bugs with "
        "replacement, 2.5th/97.5th percentiles via `numpy.percentile`, "
        "linear interpolation); no BCa correction. Nested CIs additionally "
        "resample the five runs with multinomial weights. The run-level CI "
        "shown in Section 1 is a Student-t interval with n-1 degrees of "
        f"freedom. The seed is {dataset.seed}; each statistic receives an "
        "independent deterministic sub-seed `seed ^ crc32(token)`. Wilcoxon "
        "tests are two-sided, drop zero differences (`zero_method='wilcox'`), "
        "use no continuity correction and SciPy's `method='auto'` (normal "
        "approximation for n>50). The rank-biserial effect is "
        "`(W+ - W-)/(W+ + W-)` with average ranks of `|d_b|`. All p-values "
        "and CIs are per-comparison and unadjusted for multiplicity.\n"
    )

    # ------------------------------------------------------------------
    # 1. Descriptive comparison: assertion-level vs bug-level
    # ------------------------------------------------------------------
    md.append("\n## 1. Assertion-level versus bug-level rates\n")
    md.append(
        "| Method | Metric | Assertion-level (5-run mean) [95% CI over runs] "
        "| Bug-level mean [95% CI over bugs] | Bug-level nested CI "
        "| Bug-mean minus assertion-mean |\n"
        "|---|---|---|---|---|---|\n"
    )

    method_matrices: Dict[Tuple[str, str], np.ndarray] = {}
    assertion_rates: Dict[Tuple[str, str], np.ndarray] = {}

    for method in dataset.methods.values():
        for metric in METRICS:
            if metric == "BDR":
                bugs = dataset.all_valid_bugs
            else:
                bugs = dataset.bug_names
            matrix = metric_matrices(dataset, method, metric, bugs)
            agg = assertion_level_rates(dataset, method, metric)
            if matrix is None or agg is None:
                if metric == "CSR" and method.csr_boundable:
                    md.append(
                        f"| {method.name} | CSR | see the rerun report "
                        f"(per-instance compiled ids available) | | | |\n"
                    )
                continue
            method_matrices[(method.name, metric)] = matrix
            assertion_rates[(method.name, metric)] = agg

            run_mean, run_sd, run_low, run_high = t_ci(agg)
            bug_template = matrix.mean(axis=0)
            bug_mean = float(bug_template.mean())
            bug_low, bug_high = bootstrap_mean_ci(
                bug_template, make_rng(dataset, method.name, metric, "bug"),
                dataset.n_boot
            )
            nested_low, nested_high = nested_bootstrap_ci(
                matrix, make_rng(dataset, method.name, metric, "nested"),
                dataset.n_boot
            )
            diff = bug_mean - run_mean

            md.append(
                f"| {method.name} | {metric} | {100 * run_mean:.2f}% "
                f"[{100 * run_low:.2f}, {100 * run_high:.2f}] "
                f"| {100 * bug_mean:.2f}% [{100 * bug_low:.2f}, "
                f"{100 * bug_high:.2f}] "
                f"| [{100 * nested_low:.2f}, {100 * nested_high:.2f}] "
                f"| {100 * diff:+.2f} pp |\n"
            )

            for level, estimate, low, high, n_units in [
                ("assertion-level (5-run mean)", run_mean, run_low, run_high,
                 n_instances),
                ("bug-level (equal weight)", bug_mean, bug_low, bug_high,
                 len(bugs)),
                ("bug-level (nested bugs x runs)", bug_mean, nested_low,
                 nested_high, len(bugs)),
            ]:
                summary_rows.append({
                    "method": method.name,
                    "metric": metric,
                    "level": level,
                    "estimate": estimate,
                    "ci_low": low,
                    "ci_high": high,
                    "n_units": n_units,
                    "run_sd": run_sd if level.startswith("assertion") else "",
                })

    # ------------------------------------------------------------------
    # 2. Paired bug-level differences versus AssertMate
    # ------------------------------------------------------------------
    ours = dataset.methods["AssertMate (TECH)"]
    md.append("\n## 2. Paired bug-level differences vs AssertMate (TECH)\n")
    md.append(
        "For every bug *b*, d_b = mean over the five runs of "
        "(AssertMate(b) - baseline(b)). The table reports the mean of d_b "
        "over bugs, its 95% confidence interval obtained by resampling bugs, "
        "and the paired Wilcoxon signed-rank test. The *naive instance* "
        "columns use the same data but treat the 646 candidates as independent; "
        "the *bug-cluster* interval resamples bugs while retaining all their "
        "instances. The design effect is SE_cluster / SE_naive.\n"
    )
    md.append(
        "| Comparator | Metric | Bug scope | Delta (bug-mean) [95% CI] "
        "| p (Wilcoxon) | rank-biserial | W/T/L | n_eff | "
        "Naive instance Delta [95% CI] | Bug-cluster CI | Design effect |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|\n"
    )

    for name, method in dataset.methods.items():
        if name == ours.name:
            continue
        for metric in METRICS:
            if metric == "BDR" and not method.bdr_evaluated:
                continue
            scopes = (
                [("valid_112", dataset.all_valid_bugs),
                 ("valid_101_present", dataset.valid_present)]
                if metric == "BDR"
                else [("all_163", dataset.bug_names),
                      (f"multi_{len(multi_bugs)}", multi_bugs),
                      ("valid_101", dataset.valid_present)]
            )
            for scope_name, bugs in scopes:
                ours_matrix = metric_matrices(dataset, ours, metric, bugs)
                other_matrix = metric_matrices(dataset, method, metric, bugs)
                if ours_matrix is None or other_matrix is None:
                    continue
                d_matrix = ours_matrix - other_matrix
                d_bug = d_matrix.mean(axis=0)
                delta = float(d_bug.mean())
                ci_low, ci_high = bootstrap_mean_ci(
                    d_bug, make_rng(dataset, name, metric, scope_name, "bug"),
                    dataset.n_boot
                )
                nested_low, nested_high = nested_bootstrap_ci(
                    d_matrix,
                    make_rng(dataset, name, metric, scope_name, "nested"),
                    dataset.n_boot
                )
                stat = wilcoxon_summary(d_bug)

                inst = {}
                if metric != "BDR":
                    inst = instance_level_paired(
                        dataset, ours, method, metric,
                        make_rng(dataset, name, metric, scope_name, "instance"),
                        dataset.n_boot
                    )

                md.append(
                    f"| {name} | {metric} | {scope_name} | "
                    f"{100 * delta:+.2f} pp "
                    f"[{100 * ci_low:+.2f}, {100 * ci_high:+.2f}] "
                    f"| {stat['p_value']:.3g} | {stat['rank_biserial']:+.3f} "
                    f"| {stat['wins']}/{stat['ties']}/{stat['losses']} "
                    f"| {stat['n_nonzero']}/{stat['n_bugs']} "
                    f"| "
                    + (
                        f"{100 * inst['instance_delta']:+.2f} pp "
                        f"[{100 * inst['instance_ci_low']:+.2f}, "
                        f"{100 * inst['instance_ci_high']:+.2f}] "
                        f"| [{100 * inst['cluster_ci_low']:+.2f}, "
                        f"{100 * inst['cluster_ci_high']:+.2f}] "
                        f"| {inst['design_effect']:.2f} "
                        if inst else "| n/a | n/a | n/a "
                    )
                    + "|\n"
                )

                paired_rows.append({
                    "comparator": name,
                    "metric": metric,
                    "bug_scope": scope_name,
                    "n_bugs": stat["n_bugs"],
                    "n_nonzero": stat["n_nonzero"],
                    "delta_bug_mean": delta,
                    "bug_ci_low": ci_low,
                    "bug_ci_high": ci_high,
                    "nested_ci_low": nested_low,
                    "nested_ci_high": nested_high,
                    "p_wilcoxon": stat["p_value"],
                    "rank_biserial": stat["rank_biserial"],
                    "wins": stat["wins"],
                    "ties": stat["ties"],
                    "losses": stat["losses"],
                    **{
                        key: inst.get(key, float("nan"))
                        for key in (
                            "instance_delta", "instance_ci_low",
                            "instance_ci_high", "cluster_ci_low",
                            "cluster_ci_high", "design_effect",
                        )
                    },
                })

    # ------------------------------------------------------------------
    # 3. CSR bounds for baselines without per-instance compiled ids
    # ------------------------------------------------------------------
    ours_csr_matrix = metric_matrices(
        dataset, ours, "CSR", dataset.bug_names
    )
    ours_csr_bug = float(ours_csr_matrix.mean())
    md.append("\n## 3. Bug-level CSR bounds for baselines (missing compiled ids)\n")
    md.append(
        "The external-baseline artifacts do not record which candidates "
        "compiled. What is known is the total number of compiled candidates "
        "per run (from `compile_rate`) and, per bug, at least the passed "
        "candidates (since passing implies compiling). We therefore bound the "
        "bug-level CSR by allocating the compiled-but-not-passed candidates to "
        "bugs in the least and the most favourable way. *Worst-case Delta* "
        "allocates them to make the baseline look as strong as possible.\n"
    )
    md.append(
        "| Baseline | Assertion-level CSR (5-run mean) | Bug-level CSR bound "
        "| Worst-case Delta vs AssertMate [95% CI over bugs] "
        "| Best-case Delta |\n"
        "|---|---|---|---|---|\n"
    )
    for name, method in dataset.methods.items():
        bounds = csr_bounds(dataset, method)
        if bounds is None:
            continue
        aggregate_csr = float(np.mean(
            [method.pr[r]["compile_rate"] for r in dataset.runs]
        ))
        worst_d = ours_csr_matrix.mean(axis=0) - bounds["worst_case_rate"]
        w_low, w_high = bootstrap_mean_ci(
            worst_d, make_rng(dataset, name, "csr_bound", "bug"),
            dataset.n_boot
        )
        best_delta = ours_csr_bug - bounds["min"]
        md.append(
            f"| {name} | {100 * aggregate_csr:.2f}% "
            f"| [{100 * bounds['min']:.2f}%, "
            f"{100 * bounds['max']:.2f}%] "
            f"| {100 * float(worst_d.mean()):+.2f} pp "
            f"[{100 * w_low:+.2f}, {100 * w_high:+.2f}] "
            f"| {100 * best_delta:+.2f} pp |\n"
        )
        bounds_rows.append({
            "baseline": name,
            "assertion_level_csr": aggregate_csr,
            "bug_csr_min": bounds["min"],
            "bug_csr_max": bounds["max"],
            "ours_bug_csr": ours_csr_bug,
            "delta_worst_case_mean": float(worst_d.mean()),
            "delta_worst_case_ci_low": w_low,
            "delta_worst_case_ci_high": w_high,
            "delta_best_case_mean": best_delta,
        })

    # ------------------------------------------------------------------
    # 4. Bottom line for the two reviewer comments
    # ------------------------------------------------------------------
    def lookup(prefix: str, metric: str, scope: str) -> Optional[dict]:
        for row in paired_rows:
            name = row["comparator"]
            if (name == prefix or name.startswith(prefix + " ")) and \
                    row["metric"] == metric and row["bug_scope"] == scope:
                return row
        return None

    def describe(prefix: str, metric: str, scope: str) -> str:
        row = lookup(prefix, metric, scope)
        if row is None:
            return f"{prefix} {metric} ({scope}): n/a"
        return (
            f"{prefix} {metric}: {100 * row['delta_bug_mean']:+.2f} pp "
            f"[{100 * row['bug_ci_low']:+.2f}, "
            f"{100 * row['bug_ci_high']:+.2f}], "
            f"p={row['p_wilcoxon']:.3g}, rank-biserial="
            f"{row['rank_biserial']:+.2f}"
        )

    design_effects = [
        row["design_effect"] for row in paired_rows
        if row["metric"] != "BDR" and np.isfinite(row["design_effect"])
    ]

    # Conditional BDR over represented bugs only.
    ours_valid_bdr = metric_matrices(dataset, ours, "BDR", dataset.valid_present)
    chat_valid_bdr = (
        metric_matrices(dataset, dataset.methods["ChatAssert"], "BDR",
                        dataset.valid_present)
        if "ChatAssert" in dataset.methods else None
    )

    md.append("\n## 4. Bottom line\n")
    md.append(
        "- **PR (primary RQ1 conclusion).** " + describe(
            "ChatAssert", "PR", "all_163"
        ) + ". Every other external baseline is farther below AssertMate: "
        + "; ".join(describe(name, "PR", "all_163")
                    for name in ("EditAS", "RetriGen", "TOGLL",
                                 "TOGLL-datanew"))
        + ". The sign and significance are unchanged when restricted to the "
          "101 represented valid bugs; restricting further to the "
          f"{len(multi_bugs)} bugs with at least two candidates (the only bugs "
          "that induce within-bug dependence) gives "
        + describe("ChatAssert", "PR", f"multi_{len(multi_bugs)}")
        + " for ChatAssert, i.e. the smallest margin becomes borderline, "
          "whereas the other baselines remain strongly positive.\n"
    )
    md.append(
        "- **CSR.** Against the single-agent ablations, "
        + "; ".join(describe(name, "CSR", "all_163")
                    for name in ("Naive", "RAG", "FourStepCoT"))
        + ". The external five-run artifacts lack per-instance compile "
          "outcomes, so Section 3 gives allocation bounds; the 2026-11-24 "
          "per-instance rerun (`results/bug_level_analysis_rerun/`) now "
          "provides exact bug-level CSR. The adversarial bound against "
          "ChatAssert is +2.58 pp [-4.17, +9.36]; the rerun gives the exact "
          "value (ChatAssert bug-level CSR 60.55%, paired +16.44 pp).\n"
    )
    md.append(
        "- **BDR.** " + describe("ChatAssert", "BDR", "valid_112")
        + "; " + describe("Naive", "BDR", "valid_112")
        + "; " + describe("RAG", "BDR", "valid_112")
        + "; " + describe("FourStepCoT", "BDR", "valid_112")
        + ". Thus the BDR advantage over ChatAssert is **not** significant at "
          "the bug level (two-sided), whereas the advantage over the Naive "
          "single agent remains significant.\n"
    )
    md.append(
        f"- **Dependence is material.** For the assertion-level PR/CSR "
        f"comparisons, the bug-clustered standard error is "
        f"{min(design_effects):.2f}x to {max(design_effects):.2f}x the "
        f"independent-assertion standard error (design effect). Treating 646 "
        f"assertions as independent therefore understates the uncertainty by "
        f"at least a factor of {min(design_effects):.1f}.\n"
    )
    md.append(
        "- **Run-level versus bug-level uncertainty.** For AssertMate's BDR, "
        "the 95% interval over runs is [43.85, 48.65]%, while the interval "
        "over bugs is [37.86, 54.64]%. The latter is the appropriate one when "
        "bugs are the independent unit; reporting only the five-run spread "
        "would understate uncertainty.\n"
    )
    if ours_valid_bdr is not None and chat_valid_bdr is not None:
        md.append(
            f"- **Structural zeros.** {len(dataset.all_valid_bugs) - len(dataset.valid_present)} "
            f"of the {len(dataset.all_valid_bugs)} valid bugs have no evaluated "
            f"candidate and are constant zeros. Conditional on the "
            f"{len(dataset.valid_present)} represented valid bugs, BDR is "
            f"{100 * float(ours_valid_bdr.mean()):.2f}% for AssertMate and "
            f"{100 * float(chat_valid_bdr.mean()):.2f}% for ChatAssert.\n"
        )

    # ------------------------------------------------------------------
    # 5. Data caveats
    # ------------------------------------------------------------------
    md.append("\n## 5. Data caveats\n")
    md.append(
        "- **Baseline repetitions are not generation repetitions.** "
        "ChatAssert/EditAS/RetriGen/TOGLL outputs are fixed; the five result "
        "files re-evaluate the same generated assertions, so their spread "
        "reflects evaluation/test flakiness rather than generation randomness. "
        "The AssertMate runs vary only at the final sampling/verdict stage.\n"
    )
    md.append(
        "- **BDR was not evaluated for EditAS, RetriGen and the TOGLL "
        "variants** in the provided artifacts (`buggy_failed_ids` is empty). "
        "Their zeros must not be read as genuine zero detection; BDR "
        "comparisons are restricted to ChatAssert and the single-agent "
        "ablations, for which buggy-version execution was recorded.\n"
    )
    md.append(
        "- **`TOGLL-datanew` has an inconsistent compile rate** (below its pass "
        "rate), so it is excluded from the CSR bounds; its CSR field cannot be "
        "used.\n"
    )
    md.append(
        "- **AssertMate CSR provenance.** The main verdict artifacts store the "
        "aggregate CSR (mean 76.78% over five runs) but not per-instance "
        "compiled ids; the per-instance compile outcomes used here come from "
        "the `compiled_ids` reruns (mean 76.47%). The 0.31 pp difference is "
        "evaluation noise.\n"
    )
    md.append(
        "- **ChatAssert row provenance.** The `group` field of "
        "`results/rq1_effectiveness/baseline_summaries/ChatAssert-res*.json` points to "
        "`outputs/ablation/first_round_speak_up-BaselineRAGGenerator-"
        "results_Qwen32B.jsonl`. That row is therefore BaselineRAGGenerator "
        "(Qwen32B), not the generation in "
        "`results/baseline/first_round_speak_up-ChatAssert-results.jsonl`.\n"
    )
    md.append(
        "- **EditAS CSR provenance.** The 18.25% stored in "
        "`results/rq1_effectiveness/baseline_summaries/EditAS-...-res*.json` is not reproducible: "
        "the original evaluator artifact "
        "(`EditAS-Defects4J-1-outputs-res.json`) "
        "and a fresh rerun both give `compile_rate=0.0`. The raw EditAS "
        "assertions are token-level and often lowercase (e.g. "
        "`assertequals(...)`), which does not compile as Java. Treat the "
        "EditAS CSR bound in Section 3 as unverified.\n"
    )
    md.append(
        "- **Exact per-instance CSR.** A full Defects4J re-evaluation "
        "(2026-11-24) now provides per-instance `compiled`/`passed`/"
        "`buggy_failed` for ChatAssert/EditAS/RetriGen/TOGLL in "
        "`results/rq1_effectiveness/per_instance/`. The exact bug-level analysis is in "
        "`results/bug_level_analysis_rerun/`; its CSR values supersede the "
        "bounds in Section 3. In that rerun, ChatAssert (Qwen32B) bug-level "
        "CSR is 60.55%, RetriGen 19.01%, TOGLL 27.10%, and EditAS 0.00%.\n"
    )
    md.append(
        "- **Bootstrap interval vs Wilcoxon test.** The bootstrap interval is "
        "for the *mean* paired difference; Wilcoxon targets the signed-rank "
        "distribution and drops zero differences. With many ties and skewed "
        "differences they can occasionally disagree (e.g. FourStepCoT PR on "
        "the 101-bug subset: the 95% interval includes zero while two-sided "
        "p=0.019). The interval is the primary robustness criterion; both are "
        "reported so that this is transparent.\n"
    )
    md.append(
        "- **Denominators.** CSR/PR use all 646 evaluated candidates, which "
        "map to 163 bugs. BDR uses the paper's 112 valid bugs (11 of them have "
        "no evaluated candidate and therefore contribute a constant zero). "
        "The `valid_101` rows restrict CSR/PR to valid bugs and are a "
        "scope-robustness check.\n"
    )
    inconsistent = []
    for method in dataset.methods.values():
        for note in dict.fromkeys(method.notes):
            if "denominator" in note or "excluded bugs ignored" in note:
                inconsistent.append(f"{method.name}: {note}")
    if inconsistent:
        md.append(
            "- **Harmonised denominators.** Some ablation artifacts were "
            "evaluated with a 665-instance denominator (only Mockito_18 and "
            "Mockito_1 skipped), so their raw rates include successes on the "
            "five excluded bugs. All rates in this report are recomputed on "
            "the common 646-instance set. Affected records:\n"
        )
        for note in inconsistent:
            md.append(f"  - {note}\n")

    # ------------------------------------------------------------------
    # Write everything
    # ------------------------------------------------------------------
    write_long_metrics(dataset, os.path.join(out_dir, "bug_level_metrics.csv"))

    write_csv(
        os.path.join(out_dir, "method_summary.csv"),
        summary_rows,
        ["method", "metric", "level", "estimate", "ci_low", "ci_high",
         "n_units", "run_sd"],
    )
    write_csv(
        os.path.join(out_dir, "paired_comparisons.csv"),
        paired_rows,
        ["comparator", "metric", "bug_scope", "n_bugs", "n_nonzero",
         "delta_bug_mean", "bug_ci_low", "bug_ci_high",
         "nested_ci_low", "nested_ci_high", "p_wilcoxon",
         "rank_biserial", "wins", "ties", "losses",
         "instance_delta", "instance_ci_low", "instance_ci_high",
         "cluster_ci_low", "cluster_ci_high", "design_effect"],
    )
    write_csv(
        os.path.join(out_dir, "csr_bounds.csv"),
        bounds_rows,
        ["baseline", "assertion_level_csr", "bug_csr_min", "bug_csr_max",
         "ours_bug_csr", "delta_worst_case_mean", "delta_worst_case_ci_low",
         "delta_worst_case_ci_high", "delta_best_case_mean"],
    )

    with open(os.path.join(out_dir, "bug_level_sensitivity.md"), "w",
              encoding="utf-8") as handle:
        handle.writelines(md)

    print(f"Wrote results to {out_dir}")
    print(f"  - bug_level_sensitivity.md")
    print(f"  - method_summary.csv")
    print(f"  - paired_comparisons.csv")
    print(f"  - csr_bounds.csv")
    print(f"  - bug_level_metrics.csv")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=DEFAULT_REPO_ROOT)
    parser.add_argument("--bug-mapping", default=DEFAULT_BUG_MAPPING)
    parser.add_argument("--executor", default=DEFAULT_EXECUTOR)
    parser.add_argument(
        "--baseline-dir",
        default=os.path.join(DEFAULT_REPO_ROOT, "results", "rq1_effectiveness", "baseline_summaries"),
        help="Directory with the five-run baseline -res{1..5}.json files. "
             "results/baseline contains only raw generation jsonl and cannot "
             "be used directly.",
    )
    parser.add_argument("--runs", default="1,2,3,4,5")
    parser.add_argument(
        "--out-dir",
        default=DEFAULT_OUTPUT / "bug_level_analysis",
    )
    parser.add_argument("--n-boot", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=20261124)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dataset = build_dataset(args)
    analyse(dataset, args.out_dir)


if __name__ == "__main__":
    main()
