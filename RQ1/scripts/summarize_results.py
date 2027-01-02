"""Aggregate explicit RQ1 runs without mixing the main and CSR-list evaluations."""
import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAVED = ROOT / "results/rq1_effectiveness"
BUGS = (ROOT.parent / "datasets/human_written_prefixes/evaluation/RQ1_bug_ids.txt").read_text().split()
VERDICT = "verdict_final-multiple-results-with-confidence-individual-reranked"
AGENTS = ("NaiveGenerator", "RAGGenerator", "FourStepCoTGenerator")
BASELINES = {
    "EditAS": "EditAS-Defects4J-1-outputs",
    "RetriGen": "RetriGen-Defects4J-RQ1-outputs",
    "TOGLL": "togll",
    "TOGLL-DN": "result_togll_datanew",
    "BaselineRAG-Qwen32B": "ChatAssert",
}


def read_scores(file, executed=False):
    with file.open(encoding="utf-8") as stream:
        data = json.load(stream)
    prefix = "executed_" if executed else ""
    try:
        compiled = data["compile_rate"]
        passed = data[prefix + "pass_rate"]
        detected = data[prefix + "detected_bugs"]
    except KeyError as error:
        raise ValueError(f"{file}: expected field {error}") from error
    if not (0 <= compiled <= 1 and 0 <= passed <= 1 and isinstance(detected, list)):
        raise ValueError(f"Invalid scores in {file}")
    if "evaluated" in data and data["evaluated"] != 646:
        raise ValueError(f"{file}: the main comparison requires 646 evaluated pairs")
    return compiled, passed, len(set(detected).intersection(BUGS))


def per_instance(file):
    data = json.loads(file.read_text(encoding="utf-8"))
    n = data["n_records"]
    return (len(set(data["compiled_ids"])) / n, len(set(data["passed_ids"])) / n,
            len(set(data["detected_bugs"]).intersection(BUGS)))


def aggregate(args):
    methods = ({"Judge-no-confidence": "verdict_final-multiple-results-individual-reranked"}
               if args.no_confidence else {"AssertMate": VERDICT})
    if args.agents:
        methods.update({name: f"first_round_multiple_responses-{name}-results" for name in AGENTS})
    for name, stem in methods.items():
        scores = {}
        for i in args.runs:
            root = args.results / "compiled_ids" if args.csr_list else args.results
            file = root / f"run_{i}" / f"{stem}-res.json"
            scores[i] = read_scores(file, args.executed)
        yield name, scores
    if args.baselines:
        for name, stem in BASELINES.items():
            yield name, {i: read_scores(SAVED / "baseline_summaries" / f"{stem}-res{i}.json")
                         for i in args.runs}
        yield "ChatAssert-proper", {1: per_instance(SAVED / "per_instance/ChatAssert-proper-ids.json")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=SAVED)
    parser.add_argument("--runs", nargs="+", type=int, default=[1, 2, 3, 4, 5])
    parser.add_argument("--agents", action="store_true")
    parser.add_argument("--baselines", action="store_true", help="Include the archived baseline scores")
    parser.add_argument("--csr-list", action="store_true", help="Read only the compiled_ids evaluations")
    parser.add_argument("--no-confidence", action="store_true", help="Summarize a rerun of the alternative Judge")
    parser.add_argument("--executed", action="store_true", help="Use executed passes from new evaluations")
    args = parser.parse_args()
    if min(args.runs) < 1 or len(args.runs) != len(set(args.runs)):
        parser.error("--runs requires distinct positive integers")
    if args.no_confidence and args.results.resolve() == SAVED:
        parser.error("Use run_rq1.py evaluate --source saved --no-confidence, then pass --results runs/RQ1-replay")
    if args.agents and args.results.resolve() == SAVED and not args.csr_list:
        parser.error("Select --csr-list for the archived per-agent compilation results")
    if args.executed and args.baselines:
        parser.error("--baselines uses the historical scoring rule")
    if not BUGS or len(BUGS) != len(set(BUGS)):
        parser.error("Invalid benchmark bug list")
    try:
        results = list(aggregate(args))
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["method", "run", "CSR", "PR_executed" if args.executed else "PR_adjusted",
                     "detected_bugs", f"BDR/{len(BUGS)}"])
    for method, scores in results:
        rows = list(scores.items())
        rows.append(("mean", tuple(map(statistics.mean, zip(*scores.values())))))
        for run, (csr, pr, bugs) in rows:
            writer.writerow([method, run, f"{csr:.2%}", f"{pr:.2%}", f"{bugs:g}", f"{bugs/len(BUGS):.2%}"])


if __name__ == "__main__":
    main()
