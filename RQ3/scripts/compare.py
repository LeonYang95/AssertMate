"""Report the six RQ3 methods from five sets of execution summaries."""

import argparse
import json
from statistics import mean

from rq3_data import FIELDS, RUNS, STEMS, add_results_args, populations, read_result, result_path


def compare(results=None, judge="csr-list"):
    _, kept, bugs, _ = populations()
    totals = {"CSR": len(kept), "PR": len(kept), "BDR": len(bugs)}
    rows = []
    for method in STEMS:
        records = []
        for run in RUNS:
            path = result_path(method, run, results, judge)
            main = results is None and method == "Judge" and judge == "main"
            counts, _ = read_result(path, require_compiled=not main)
            records.append({"run": run, "source": str(path), "counts": counts,
                            "rates": {m: counts[m] / totals[m] for m in FIELDS}})
        rows.append({"method": method, "runs": records,
                     "mean": {m: mean(row["rates"][m] for row in records) for m in FIELDS}})
    return {"denominators": totals, "PR": "adjusted", "judge": str(results) if results else judge,
            "methods": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_results_args(parser)
    parser.add_argument("--judge", choices=("csr-list", "main"),
                        help="Saved Judge evaluation (default: csr-list)")
    parser.add_argument("--json", action="store_true", help="Include source files, counts and rates as JSON")
    args = parser.parse_args()
    if args.results is not None and args.judge:
        parser.error("--judge selects a saved evaluation and cannot be combined with --results")
    try:
        report = compare(args.results, args.judge or "csr-list")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
        return
    print(f"Judge = {report['judge']} | CSR and adjusted PR over 646 pairs | BDR over 112 bugs")
    print(f"{'Method':<10} {'Run':>5} {'CSR':>14} {'PR (adjusted)':>15} {'BDR':>14}")
    for row in report["methods"]:
        for item in row["runs"]:
            cells = [f"{item['counts'][m]:>4} ({item['rates'][m]:7.2%})" for m in FIELDS]
            print(f"{row['method']:<10} {item['run']:>5}  " + "  ".join(cells))
        print(f"{row['method']:<10}  Mean " + "  ".join(f"{v:>13.2%}" for v in row["mean"].values()))


if __name__ == "__main__":
    main()
