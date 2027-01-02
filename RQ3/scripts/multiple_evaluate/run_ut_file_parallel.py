#!/usr/bin/env python3
"""Parallel UT evaluation for an arbitrary RQ3 result file.

Denominator: the five bugs excluded by the paper
(Mockito_18, Mockito_1, Mockito_22, Math_100, Mockito_24) are dropped, leaving
the 646-instance denominator used by the existing table artifacts.

Usage (from anywhere; the driver sets JAVA_HOME/PATH/PERL5LIB):
    python3 RQ3/scripts/multiple_evaluate/run_ut_file_parallel.py \
        --input_base runs/RQ3/run_1 \
        --file voting_speak_up-final-results.jsonl \
        --workers 16
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rq3_data import EXCLUDED, UT, ensure_output

UT_ROOT = str(UT)
sys.path.insert(0, UT_ROOT)

SKIP_BUGS = EXCLUDED


def parse_args():
    parser = argparse.ArgumentParser(description='Parallel evaluation of one result file')
    parser.add_argument('--input_base', required=True,
                        help='directory containing the file')
    parser.add_argument('--file', required=True,
                        help='file name inside --input_base to evaluate')
    parser.add_argument('--workers', type=int, default=16,
                        help='maximum parallel defects4j workers')
    return parser.parse_args()


def main():
    args = parse_args()
    input_base = os.path.abspath(args.input_base)
    file_path = str(ensure_output(os.path.join(input_base, args.file)))
    if not os.path.exists(file_path):
        raise FileNotFoundError(file_path)

    import utils.UTExecutor as ex
    from loguru import logger

    data = []
    with open(file_path, 'r', encoding='utf-8') as reader:
        for line in reader:
            line = line.strip()
            if line:
                data.append(json.loads(line))
    logger.info(f'Loaded {len(data)} instances from {file_path}')

    # Some result files (e.g. vote_from_multisample.py) store the final
    # response as a bare assertion instead of a fenced code block.  The
    # extractors used by UTExecutor only parse fenced blocks, so normalise
    # those records in place before evaluation.
    groups = defaultdict(list)
    normalised = 0
    for instance in data:
        comparison_instance = ex.comparison_group[instance['id']]
        groups[comparison_instance['bug_id']].append(instance)
        focal_method = comparison_instance['focal_method']
        if instance['focal_method'] == hashlib.md5(focal_method.encode('utf-8')).hexdigest():
            instance['focal_method'] = focal_method
        response = instance.get('response')
        if isinstance(response, str):
            stripped = response.strip()
            if stripped and '```' not in stripped and stripped.startswith('assert'):
                instance['response'] = '```java\n' + stripped + '\n```'
                normalised += 1
    if normalised:
        logger.info(f'Wrapped {normalised} bare assertion responses in code fences')

    eligible = [group for bug_id, group in groups.items() if bug_id not in SKIP_BUGS]
    kept = {instance['id'] for group in eligible for instance in group}
    if not kept:
        raise RuntimeError('No instances left after excluding skipped bugs')

    # PR / accuracy / bug detection (bug-group parallel).
    passed_ids = set()
    corrected_ids = set()
    executed_ids = set()
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        for record in executor.map(ex.cal_pass_rate, eligible):
            passed_ids.update(record['passed-ids'])
            corrected_ids.update(record['corrected-ids'])
            executed_ids.update(record['executed-ids'])
        failed = {i for ids in executor.map(ex.bug_detect, groups.values()) for i in ids}
    failed_ids = [instance['id'] for instance in data if instance['id'] in failed]
    detected_bugs = sorted({ex.comparison_group[i]['bug_id'] for i in passed_ids & failed})

    # Compile rate (same accounting as compute_compile_rate_cot.py).
    def compile_worker(instance):
        comparison_instance = ex.comparison_group[instance['id']]
        bug_id = comparison_instance['bug_id']
        model_response = ''
        if 'response' in instance:
            model_response = instance['response']
        elif 'history' in instance and 'responses' not in instance:
            model_response = instance['history'][-1]['content']
        elif 'unanimous_conclusion' in instance:
            model_response = f"```java\n{instance['unanimous_conclusion']}\n```\n"
        elif 'responses' in instance:
            max_prob = -1
            for one_response, prob in zip(instance['responses'], instance['probs']):
                if prob > max_prob:
                    max_prob = prob
                    model_response = one_response

        generated_assertion = ex.extract_assertion_from_response(model_response)
        if generated_assertion == '':
            return False
        new_test_case = ex._build_test_case(
            instance, comparison_instance, generated_assertion)
        if not new_test_case:
            return False
        new_test_class = comparison_instance['test_class']['text'].replace(
            comparison_instance['parent_test_case'], new_test_case)
        test_case_file = comparison_instance['test_file']
        original_test_class = Path(test_case_file).read_bytes()
        try:
            with open(test_case_file, 'w', encoding='utf-8') as writer:
                writer.write(new_test_class)
            cwd = ex.d4j_project_base / bug_id / 'fixed'
            ret = subprocess.run(
                ['defects4j', 'compile'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(cwd))
            return ret.returncode == 0
        finally:
            Path(test_case_file).write_bytes(original_test_class)

    def compile_group(group):
        return [instance['id'] for instance in group if compile_worker(instance)]

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        compiled_ids = {i for ids in executor.map(compile_group, eligible) for i in ids}

    n = len(kept)
    ret = {
        'group': os.path.abspath(file_path),
        'accuracy': len(corrected_ids) / n,
        'compile_rate': len(compiled_ids) / n,
        'pass_rate': len(passed_ids) / n,
        'executed_pass_rate': len(executed_ids) / n,
        'detected_bugs': detected_bugs,
        'corrected_ids': sorted(corrected_ids),
        'passed_ids': sorted(passed_ids),
        'compiled_ids': sorted(compiled_ids),
        'buggy_failed_ids': list(failed_ids),
        'denominator': n,
        'skipped_bugs': sorted(SKIP_BUGS),
    }
    output_path = file_path[:-len('.jsonl')] + '-res.json' if file_path.endswith('.jsonl') \
        else file_path + '-res.json'
    with open(output_path, 'w', encoding='utf-8') as writer:
        writer.write(json.dumps(ret, ensure_ascii=False))
    logger.info(
        f'Done {os.path.basename(file_path)}: CSR {ret["compile_rate"]:.2%} '
        f'Adjusted PR {ret["pass_rate"]:.2%} BDR {len(detected_bugs)}/112 -> {output_path}')


if __name__ == '__main__':
    main()