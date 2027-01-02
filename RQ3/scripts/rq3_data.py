"""File layout, populations and result checks shared by the RQ3 reports."""

import json
import math
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UT = ROOT / "RQ1/scripts/test_execution"
EVALUATION = ROOT / "datasets/human_written_prefixes/evaluation"
ORACLE = ROOT / "AssertMate"
SAVED_RQ1 = ROOT / "RQ1" / "results"
SAVED_RQ3 = ROOT / "RQ3" / "results"
RUNS = range(1, 6)
AGENTS = {"CGA": "NaiveGenerator", "RAGA": "RAGGenerator", "CoTA": "FourStepCoTGenerator"}
STEMS = {
    **{name: f"first_round_speak_up-{actor}-results" for name, actor in AGENTS.items()},
    "Voting": "voting_speak_up-final-results",
    "Debate": "debate_multiple-final-results",
    "Judge": "verdict_final-multiple-results-with-confidence-individual-reranked",
}
EXCLUDED = {"Mockito_18", "Mockito_1", "Mockito_22", "Math_100", "Mockito_24"}
FIELDS = {"CSR": "compiled_ids", "PR": "passed_ids", "BDR": "detected_bugs"}


def ensure_output(path):
    path = Path(path).resolve()
    for saved in (SAVED_RQ1, SAVED_RQ3, EVALUATION):
        if path == saved or saved in path.parents:
            raise ValueError(f"Choose an output directory outside {saved}")
    return path


@lru_cache(maxsize=1)
def populations():
    data = EVALUATION
    ids = set(map(int, (data / "RQ1_FM_TP_pair_ids.txt").read_text().split()))
    bugs = set((data / "RQ1_bug_ids.txt").read_text().split())
    with (data / "defects4j_inputs.jsonl").open(encoding="utf-8") as stream:
        mapping = {i: json.loads(line)["bug_id"] for i, line in enumerate(stream) if i in ids}
    kept = {i for i, bug in mapping.items() if bug not in EXCLUDED}
    if mapping.keys() != ids or (len(ids), len(kept), len(bugs)) != (667, 646, 112):
        raise ValueError(f"Unexpected RQ1 evaluation population in {data}")
    return ids, kept, bugs, mapping


def run_dir(method, run, results=None, judge="csr-list"):
    if results is not None:
        return Path(results) / f"run_{run}"
    if method in ("Judge", "Debate"):
        root = SAVED_RQ1 / "rq1_effectiveness"
        if method == "Judge" and judge == "csr-list":
            root = root / "compiled_ids"
        return root / f"run_{run}"
    return SAVED_RQ3 / "rq3_single_agents_and_voting" / f"run_{run}"


def add_results_args(parser, single=False):
    parser.add_argument("--results", type=Path, help="Read run_N directories from a new RQ3 evaluation")
    if single:
        parser.add_argument("--run", type=int, choices=RUNS, default=1)


def read_result(path, *, require_compiled=True, selected=None):
    _, kept, bugs, mapping = populations()
    if selected is not None:
        kept = kept & selected
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a result object")

    def id_set(field, allowed):
        values = data.get(field)
        if not isinstance(values, list):
            raise ValueError(f"{path}: expected a list for {field}")
        ids = set(values)
        if len(ids) != len(values) or not ids <= allowed:
            raise ValueError(f"{path}: duplicate or out-of-scope IDs in {field}")
        return ids

    if data.get("denominator", data.get("evaluated", len(kept))) != len(kept):
        raise ValueError(f"{path}: expected denominator {len(kept)}")
    ids = {metric: id_set(name, bugs if metric == "BDR" else kept)
           for metric, name in FIELDS.items()
           if require_compiled or metric != "CSR" or name in data}
    for field, metric in (("compile_rate", "CSR"), ("pass_rate", "PR")):
        rate = data.get(field)
        if not isinstance(rate, (float, int)) or not 0 <= rate <= 1:
            raise ValueError(f"{path}: invalid or absent {field}")
        n = len(ids[metric]) if metric in ids else round(rate * len(kept))
        if not math.isclose(n / len(kept), rate, abs_tol=1e-9):
            raise ValueError(f"{path}: inconsistent {field} for {len(kept)} pairs")
    failed = id_set("buggy_failed_ids", set(mapping))
    if {mapping[i] for i in ids["PR"] & failed} != ids["BDR"]:
        raise ValueError(f"{path}: detected_bugs disagree with passed_ids and buggy_failed_ids")
    counts = {metric: len(items) for metric, items in ids.items()}
    counts.setdefault("CSR", round(data["compile_rate"] * len(kept)))
    return counts, ids


def result_path(method, run, results=None, judge="csr-list"):
    return run_dir(method, run, results, judge) / (STEMS[method] + "-res.json")


def read_ids(method, run, results=None):
    return read_result(result_path(method, run, results))[1]
