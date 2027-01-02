"""Aggregate one RQ2 repeated-run directory into CSR / bug detection / mutation.

Reuses the collectors in ``scripts/bug_detects_and_mutation_results.py`` but
accepts a configurable execution-report base and method directory.

Usage:

    python RQ2/scripts/evosuite_integration/scripts/rq2_aggregate_runs.py \
        --reports_base runs/RQ2/assertmate/run_1/execution-reports \
        --method_dir assertmate \
        --output runs/RQ2/assertmate/run_1/metrics.json
"""

import argparse
import importlib.util
import json
import os
import sys

CODE_BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def load_aggregator():
    path = os.path.join(CODE_BASE, 'scripts', 'bug_detects_and_mutation_results.py')
    spec = importlib.util.spec_from_file_location('rq2_aggregator', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def aggregate(reports_base, method_dir, projects=None):
    aggregator = load_aggregator()
    aggregator.CODE_BASE = os.path.abspath(reports_base)
    if projects:
        aggregator.PROJECTS = projects

    ts_counts, _ = aggregator.collect_test_suite_results(method_dir)
    pf_bugs, fp_bugs = aggregator.collect_bug_detection(method_dir)
    comp_total, comp_broken = aggregator.collect_compile_rate(method_dir)
    mut_covered, mut_killed = aggregator.collect_mutation_testing(method_dir)

    ts_total = sum(ts_counts.values())
    comp_success = comp_total - comp_broken
    metrics = {
        'method_dir': method_dir,
        'test_suites': {
            'total': ts_total,
            'pass_pass': ts_counts['pass_pass'],
            'pass_fail': ts_counts['pass_fail'],
            'fail_pass': ts_counts['fail_pass'],
            'fail_fail': ts_counts['fail_fail'],
            'missing': ts_counts['missing'],
            'different': ts_counts['pass_fail'] + ts_counts['fail_pass'],
        },
        'bug_detection': {
            'detected_suites': sum(len(v) for v in pf_bugs.values()),
            'detected_bugs': len(pf_bugs),
            'wrong_suites': sum(len(v) for v in fp_bugs.values()),
            'wrong_bugs': len(fp_bugs),
        },
        'compile_rate': {
            'total': comp_total,
            'broken': comp_broken,
            'success': comp_success,
            'rate': comp_success / comp_total if comp_total else None,
        },
        'mutation': {
            'covered': mut_covered,
            'killed': mut_killed,
            'kill_rate': mut_killed / mut_covered if mut_covered else None,
        },
    }

    if ts_total == ts_counts["missing"]:
        metrics["bug_detection"] = None
    if not ts_total:
        metrics["test_suites"] = None
    if not (ts_total or comp_total or mut_covered):
        raise ValueError(f"No execution records at {reports_base}/{method_dir}")
    return metrics


def main():
    parser = argparse.ArgumentParser(description="Aggregate one RQ2 run.")
    parser.add_argument('--reports_base', required=True,
                        help="Directory containing <method_dir>/<Project>/bug_detection and mutation.")
    parser.add_argument('--method_dir', required=True,
                        help="Method directory, e.g. assertmate.")
    parser.add_argument('--output', default='',
                        help="Optional JSON output path.")
    parser.add_argument('--projects', default='',
                        help="Space- or comma-separated project list (empty means the default 12).")
    args = parser.parse_args()

    metrics = aggregate(args.reports_base, args.method_dir, args.projects.replace(',', ' ').split())
    text = json.dumps(metrics, ensure_ascii=False, indent=2)
    print(text)
    if args.output:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, 'x', encoding='utf-8') as writer:
            writer.write(text + '\n')


if __name__ == '__main__':
    main()
