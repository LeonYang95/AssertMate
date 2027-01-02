"""Compare the Judge with CoTA on the same IDs for each of the five runs."""

import argparse
import math
import statistics

from rq3_data import FIELDS, RUNS, add_results_args, populations, read_ids


def mcnemar(rescued, lost):
    """Continuity-corrected McNemar test with one degree of freedom."""
    if rescued + lost == 0:
        return 0.0, 1.0
    chi2 = (abs(rescued - lost) - 1) ** 2 / (rescued + lost)
    return chi2, math.erfc(math.sqrt(chi2 / 2))


def paired(judge, cot, n):
    rescued, lost = len(judge - cot), len(cot - judge)
    return {
        "Judge": len(judge), "CoTA": len(cot),
        "both_success": len(judge & cot), "both_fail": n - len(judge | cot),
        "rescued": rescued, "lost": lost, "net_gain": rescued - lost,
        "rescue_rate_%": 100 * rescued / (n - len(cot)) if n > len(cot) else 0.0,
        "destructive_rate_%": 100 * lost / len(cot) if cot else 0.0,
    }


def show(label, row):
    chi2, p = mcnemar(row["rescued"], row["lost"])
    values = " ".join(f"{name}={value:.2f}" if isinstance(value, float) else f"{name}={value}"
                      for name, value in row.items())
    print(f"{label}: {values} McNemar chi2={chi2:.3f} p={p:.5g}")


def report(results, runs):
    _, kept, bugs, _ = populations()
    pairs = [(i, read_ids("Judge", i, results), read_ids("CoTA", i, results)) for i in runs]
    print("Judge vs CoTA | adjusted PR |", results or "saved RQ1 compiled_ids and RQ3 single-sample")
    for metric in FIELDS:
        n = len(bugs if metric == "BDR" else kept)
        print(f"\n{metric} (n={n})")
        rows = []
        for i, judge, cot in pairs:
            row = paired(judge[metric], cot[metric], n)
            show(f"Run {i}", row)
            rows.append(row)
        if len(rows) == 1:
            continue
        print("Five-run mean, population SD, 95% t interval (df=4)")
        for key in rows[0]:
            vals = [row[key] for row in rows]
            avg, sd = statistics.mean(vals), statistics.pstdev(vals)
            half = 2.7764451051977987 * sd / math.sqrt(5)
            print(f"  {key}: {avg:.2f} +/- {sd:.2f} [{avg-half:.2f}, {avg+half:.2f}]")
        rescued = sum(row["rescued"] for row in rows)
        lost = sum(row["lost"] for row in rows)
        chi2, p = mcnemar(rescued, lost)
        print(f"Pooled counts: rescued={rescued} lost={lost} McNemar chi2={chi2:.3f} p={p:.5g}")
        judge_any = set().union(*(j[metric] for _, j, _ in pairs))
        cot_any = set().union(*(c[metric] for _, _, c in pairs))
        show("Success in any run", paired(judge_any, cot_any, n))


def main(single=False):
    parser = argparse.ArgumentParser(description="Paired Judge vs CoTA analysis")
    add_results_args(parser, single=single)
    args = parser.parse_args()
    try:
        report(args.results, [args.run] if single else RUNS)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
