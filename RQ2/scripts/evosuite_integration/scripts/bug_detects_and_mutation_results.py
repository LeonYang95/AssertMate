#!/usr/bin/env python3
"""
Comprehensive statistics script for bug detection and mutation testing results.

Analyzes for each method:
1. Test Suites: total, pass/fail on buggy/fixed versions, different results
2. Bug Detection: unique bugs detected, wrong tests, mixed bugs
3. Compile Rate: total suites, broken, success rate
4. Mutation Testing: covered mutants, killed mutants, kill rate

Usage:
    python bug_detects_and_mutation_results.py
"""

import csv
import os
import re
from collections import defaultdict

# ======================== Configuration ========================

CODE_BASE = os.path.join(
    os.path.abspath(os.path.dirname(__file__)),
    '../../..', 'results', 'rq2_evosuite_baselines', 'evosuite-execution-reports'
)

PROJECTS = [
    'Chart', 'Cli', 'Closure', 'Codec', 'Collections',
    'Compress', 'Csv', 'Jsoup', 'Lang', 'Math', 'Mockito', 'Time'
]

METHODS = [
    ("../../repeated_runs/rq2_assertmate_run_0/execution-reports/integrated", "AssertMate"),
    ("chatassert_integrated",   "ChatAssert"),
    ("togll_integrated",        "TOGLL"),
    ("editas_integrated",       "EditAS"),
    ("retrigen_integrated",     "RetriGen"),
    ("origin_1104",             "EvoSuite"),
]


# ======================== Helper Functions ========================

def analyze_trigger_log(fpath):
    """Analyze a trigger.log file and return its outcome.

    Returns:
        'pass' - empty file or no error entries
        'fail' - error entries present
        None   - file does not exist
    """
    if not os.path.exists(fpath):
        return None
    if os.path.getsize(fpath) == 0:
        return "pass"
    with open(fpath, 'r') as f:
        content = f.read()
    if 'Error' in content or 'Exception' in content:
        return "fail"
    return "pass"


def _extract_proj_from_path(path_parts):
    """Extract project name from path components."""
    for part in path_parts:
        if part in PROJECTS:
            return part
    return None


def _test_outcomes(method_dir):
    base = os.path.join(CODE_BASE, method_dir)
    table = os.path.join(base, "test_outcomes.csv")
    if os.path.isfile(table):
        with open(table, newline="", encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                if row["project"] in PROJECTS and row["fixed"] != "compile_error":
                    yield row["project"], row["bug_id"], row["test_id"], row["fixed"], row["buggy"]
        return

    for root, dirs, files in os.walk(base):
        for fname in files:
            if not fname.endswith('.trigger.log'):
                continue
            match = re.match(r'(\d+)([bf])\.(\d+)\.trigger\.log', fname)
            if not match or match.group(2) != 'f':
                continue

            bug_id = match.group(1)
            test_id = match.group(3)
            proj = _extract_proj_from_path(os.path.relpath(root, base).split(os.sep))
            if not proj:
                continue

            fixed_log = os.path.join(root, fname)
            buggy_log = os.path.join(root, f"{bug_id}b.{test_id}.trigger.log")

            fixed_result = analyze_trigger_log(fixed_log)
            buggy_result = analyze_trigger_log(buggy_log)
            yield proj, bug_id, test_id, fixed_result, buggy_result


# ======================== Statistics Functions ========================

def collect_test_suite_results(method_dir):
    """Collect per-test-suite results on buggy/fixed versions.

    For each (bug_id, test_id) pair, reads both Xf and Xb trigger.log files,
    then classifies into:
      pass_pass: fixed pass, buggy pass
      pass_fail: fixed pass, buggy fail
      fail_pass: fixed fail, buggy pass
      fail_fail: fixed fail, buggy fail

    Returns:
        (counts_dict, detail_list)
    """
    counts = {
        'pass_pass': 0, 'pass_fail': 0,
        'fail_pass': 0, 'fail_fail': 0,
        'missing': 0,
    }
    details = []

    for proj, bug_id, test_id, fixed_result, buggy_result in _test_outcomes(method_dir):
        if fixed_result and buggy_result:
            fs = "pass" if fixed_result == "pass" else "fail"
            bs = "pass" if buggy_result == "pass" else "fail"
            counts[f"{fs}_{bs}"] += 1
            details.append({
                'proj': proj, 'bug_id': bug_id, 'test_id': test_id,
                'fixed': fixed_result, 'buggy': buggy_result,
                'fixed_simple': fs, 'buggy_simple': bs,
            })
        else:
            counts['missing'] += 1

    return counts, details


def collect_bug_detection(method_dir):
    """Collect per-bug outcome statistics.

    Groups test suites by (project, bug_id) and records each suite
    whose outcome differs between the fixed and buggy versions.

    Returns:
        (pass_fail_bugs_dict, fail_pass_bugs_dict)
        Each maps bug_key -> list of {test_id, fixed, buggy}
    """
    pass_fail_bugs = defaultdict(list)
    fail_pass_bugs = defaultdict(list)

    for proj, bug_id, test_id, fixed_result, buggy_result in _test_outcomes(method_dir):
        if not fixed_result or not buggy_result:
            continue

        fs = "pass" if fixed_result == "pass" else "fail"
        bs = "pass" if buggy_result == "pass" else "fail"
        bug_key = f"{proj}_{bug_id}"

        if fs == "pass" and bs == "fail":
            pass_fail_bugs[bug_key].append({
                'test_id': test_id,
                'fixed': fixed_result, 'buggy': buggy_result,
            })
        elif fs == "fail" and bs == "pass":
            fail_pass_bugs[bug_key].append({
                'test_id': test_id,
                'fixed': fixed_result, 'buggy': buggy_result,
            })

    return pass_fail_bugs, fail_pass_bugs


def collect_compile_rate(method_dir):
    """Collect compile rate statistics from bug_detection CSV files.

    Returns:
        (total_suites, total_broken)
    """
    total_suites = 0
    total_broken = 0

    for proj in PROJECTS:
        csv_file = os.path.join(CODE_BASE, method_dir, proj, "bug_detection")
        if not os.path.exists(csv_file):
            continue
        with open(csv_file, 'r') as f:
            lines = f.readlines()[1:]  # skip header
            for line in lines:
                parts = line.strip().split(',')
                if len(parts) >= 6:
                    total_suites += 1
                    if parts[4] == 'Broken':
                        total_broken += 1

    return total_suites, total_broken


def collect_mutation_testing(method_dir):
    """Collect mutation testing statistics from mutation CSV files.

    Returns:
        (total_covered, total_killed)
    """
    total_covered = 0
    total_killed = 0

    for proj in PROJECTS:
        mutation_file = os.path.join(CODE_BASE, method_dir, proj, "mutation")
        if not os.path.exists(mutation_file):
            continue
        with open(mutation_file, 'r') as f:
            lines = f.readlines()[1:]  # skip header
            for line in lines:
                parts = line.strip().split(',')
                if len(parts) < 8:
                    continue
                if parts[4] == '-':
                    continue
                if parts[6] != '-':
                    total_covered += int(parts[6])
                if parts[7] != '-':
                    total_killed += int(parts[7])

    return total_covered, total_killed


# ======================== Main ========================

def main():
    print("=" * 110)
    print("COMPREHENSIVE STATISTICS: BUG DETECTION AND MUTATION TESTING")
    print("=" * 110)

    all_results = []

    for method_dir, method_name in METHODS:
        print(f"\n{'=' * 110}")
        print(f"  {method_name} ({os.path.basename(method_dir)})")
        print(f"{'=' * 110}")

        # ---- 1. Test Suite Results ----
        ts_counts, ts_details = collect_test_suite_results(method_dir)
        ts_total = sum(ts_counts.values())
        ts_different = ts_counts['pass_fail'] + ts_counts['fail_pass']

        print(f"\n1. TEST SUITE RESULTS (BUGGY vs FIXED)")
        print("-" * 80)
        if ts_total > 0:
            print(f"  Total test suites:             {ts_total}")
            print(f"  Fixed Pass + Buggy Pass:       {ts_counts['pass_pass']:>6}  ({ts_counts['pass_pass']/ts_total*100:.2f}%)")
            print(f"  Fixed Pass + Buggy Fail:       {ts_counts['pass_fail']:>6}  ({ts_counts['pass_fail']/ts_total*100:.2f}%)  <- Bug Detection")
            print(f"  Fixed Fail + Buggy Pass:       {ts_counts['fail_pass']:>6}  ({ts_counts['fail_pass']/ts_total*100:.2f}%)  <- Wrong Test")
            print(f"  Fixed Fail + Buggy Fail:       {ts_counts['fail_fail']:>6}  ({ts_counts['fail_fail']/ts_total*100:.2f}%)")
            print(f"  Missing:                       {ts_counts['missing']:>6}  ({ts_counts['missing']/ts_total*100:.2f}%)")
            print(f"  Different results:             {ts_different:>6}  ({ts_different/ts_total*100:.2f}%)")
        else:
            print("  No data available.")

        # ---- 2. Bug Detection ----
        pf_bugs, fp_bugs = collect_bug_detection(method_dir)
        all_diff_bugs = set(pf_bugs.keys()) | set(fp_bugs.keys())
        both = set(pf_bugs.keys()) & set(fp_bugs.keys())
        pf_suites = sum(len(v) for v in pf_bugs.values())
        fp_suites = sum(len(v) for v in fp_bugs.values())

        print(f"\n2. BUG DETECTION")
        print("-" * 80)
        print(f"  Different results:             {pf_suites + fp_suites} suites, {len(all_diff_bugs)} unique bugs")
        print(f"  Bug Detection (Pass/Fail):     {pf_suites:>4} suites, {len(pf_bugs):>3} bugs")
        print(f"  Wrong Test (Fail/Pass):        {fp_suites:>4} suites, {len(fp_bugs):>3} bugs")
        print(f"  Mixed (both types):            {len(both):>3} bugs")

        if pf_bugs:
            print(f"\n  Detected bugs:")
            for bug_key in sorted(pf_bugs.keys()):
                marker = " [MIXED]" if bug_key in both else ""
                print(f"    {bug_key}: {len(pf_bugs[bug_key])} suite(s){marker}")

        if fp_bugs:
            print(f"\n  Wrong test bugs:")
            for bug_key in sorted(fp_bugs.keys()):
                marker = " [MIXED]" if bug_key in both else ""
                print(f"    {bug_key}: {len(fp_bugs[bug_key])} suite(s){marker}")

        # ---- 3. Compile Rate ----
        comp_total, comp_broken = collect_compile_rate(method_dir)
        comp_success = comp_total - comp_broken
        comp_rate = comp_success / comp_total if comp_total > 0 else 0

        print(f"\n3. COMPILE RATE")
        print("-" * 80)
        print(f"  Total test suites:             {comp_total}")
        print(f"  Broken (compile fail):         {comp_broken}")
        print(f"  Success:                       {comp_success}")
        print(f"  Compile Rate:                  {comp_success}/{comp_total} = {comp_rate:.2%}")

        # ---- 4. Mutation Testing ----
        mut_covered, mut_killed = collect_mutation_testing(method_dir)
        kill_rate = mut_killed / mut_covered if mut_covered > 0 else 0

        print(f"\n4. MUTATION TESTING")
        print("-" * 80)
        print(f"  Covered mutants:               {mut_covered}")
        print(f"  Killed mutants:                {mut_killed}")
        print(f"  Kill Rate:                     {mut_killed}/{mut_covered} = {kill_rate:.2%}")

        # Store for summary
        all_results.append({
            'name': method_name,
            'ts_total': ts_total,
            'ts_pass_pass': ts_counts['pass_pass'],
            'ts_pass_fail': ts_counts['pass_fail'],
            'ts_fail_pass': ts_counts['fail_pass'],
            'ts_fail_fail': ts_counts['fail_fail'],
            'ts_missing': ts_counts['missing'],
            'ts_different': ts_different,
            'det_suites': pf_suites,
            'det_bugs': len(pf_bugs),
            'wrong_suites': fp_suites,
            'wrong_bugs': len(fp_bugs),
            'diff_bugs': len(all_diff_bugs),
            'mixed_bugs': len(both),
            'comp_total': comp_total,
            'comp_broken': comp_broken,
            'comp_success': comp_success,
            'comp_rate': comp_rate,
            'mut_covered': mut_covered,
            'mut_killed': mut_killed,
            'kill_rate': kill_rate,
        })

    # ======================== Summary Tables ========================

    print("\n\n" + "=" * 110)
    print("SUMMARY TABLES")
    print("=" * 110)

    # Table 1: Test Suite Results
    print(f"\n--- Test Suite Results (Buggy vs Fixed) ---")
    print(f"{'Method':<15} {'Total':>8} {'Pass/Pass':>10} {'Pass/Fail':>10} {'Fail/Pass':>10} {'Fail/Fail':>10} {'Missing':>8} {'Different':>10}")
    print("-" * 110)
    for r in all_results:
        print(f"{r['name']:<15} {r['ts_total']:>8} {r['ts_pass_pass']:>10} {r['ts_pass_fail']:>10} "
              f"{r['ts_fail_pass']:>10} {r['ts_fail_fail']:>10} {r['ts_missing']:>8} {r['ts_different']:>10}")

    # Table 2: Bug Detection
    print(f"\n--- Bug Detection ---")
    print(f"{'Method':<15} {'Diff Suites':>12} {'Diff Bugs':>10} {'Det(S/B)':>12} {'Wrong(S/B)':>12} {'Mixed':>6}")
    print("-" * 110)
    for r in all_results:
        print(f"{r['name']:<15} {r['ts_different']:>12} {r['diff_bugs']:>10} "
              f"{r['det_suites']}/{r['det_bugs']:<9} {r['wrong_suites']}/{r['wrong_bugs']:<9} {r['mixed_bugs']:>6}")

    # Table 3: Compile Rate
    print(f"\n--- Compile Rate ---")
    print(f"{'Method':<15} {'Total':>8} {'Broken':>8} {'Success':>8} {'Rate':>12}")
    print("-" * 110)
    for r in all_results:
        print(f"{r['name']:<15} {r['comp_total']:>8} {r['comp_broken']:>8} "
              f"{r['comp_success']:>8} {r['comp_rate']:>11.2%}")

    # Table 4: Mutation Testing
    print(f"\n--- Mutation Testing ---")
    print(f"{'Method':<15} {'Covered':>10} {'Killed':>10} {'Kill Rate':>12}")
    print("-" * 110)
    for r in all_results:
        print(f"{r['name']:<15} {r['mut_covered']:>10} {r['mut_killed']:>10} {r['kill_rate']:>11.2%}")

    # Table 5: Combined Overview
    print(f"\n--- Combined Overview ---")
    print(f"{'Method':<15} {'Compile Rate':>18} {'Kill Rate':>18} {'Det Bugs':>10} {'Wrong Bugs':>10}")
    print("-" * 110)
    for r in all_results:
        comp_str = f"{r['comp_success']}/{r['comp_total']} ({r['comp_rate']:.2%})"
        kill_str = f"{r['mut_killed']}/{r['mut_covered']} ({r['kill_rate']:.2%})"
        print(f"{r['name']:<15} {comp_str:>18} {kill_str:>18} {r['det_bugs']:>10} {r['wrong_bugs']:>10}")

    print("\n" + "=" * 110)
    print("Done.")
    print("=" * 110)


if __name__ == "__main__":
    main()