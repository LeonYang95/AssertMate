"""Generate the three agents' multi-sample RQ2 outputs.

This is the RQ2/EvoSuite counterpart of ``first_round_speak_up_rerank.py``.
It loads the EvoSuite integration dataset (``defects4j_integration``) and
writes ``first_round_multiple_responses-{Naive,RAG,FourStep}Generator-results.jsonl``
for one repeated run.

Usage:
    python RQ2/scripts/first_round_speak_up_rq2.py \
        --output_base runs/RQ2/assertmate/run_1/predictions \
        --seed 888 --num_process 10
"""

import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../AssertMate')))
import argparse
from dotmap import DotMap
import json
import time
import random
from tqdm import tqdm
from loguru import logger
from agents.Generator_Impls import NaiveGenerator, RAGGenerator, FourStepCoTGenerator
from agents.base.llm import DeepSeek, Llama3_8B
from data.base.dataset_factory import dataset_factory
import yaml
import multiprocessing

code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../AssertMate'))
with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
    config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))

output_base = None

# if debugging mode.
# debug = True
debug = False


def build_model(args):
    backend = args.backend
    if args.temperature is not None:
        config[backend].temperature = args.temperature
    if args.model:
        config[backend].model = args.model
    if args.api:
        config[backend].api = args.api
    # Seed the sampling call; the multi-sample API uses temperature=1.0.
    config[backend].seed = args.seed

    if backend == 'deepseek':
        return DeepSeek(config)
    if backend == 'llama3':
        return Llama3_8B(config)
    raise ValueError(f'Unknown backend: {backend}')


def discussion(dual_groups, cache, pid, output_base, args):
    global debug
    model = build_model(args)
    members = [
        NaiveGenerator(model),
        # CoTGenerator(model),
        RAGGenerator(model),
        # AutoCoTGenerator(model),
        FourStepCoTGenerator(model)
    ]

    if debug:
        dual_groups = dual_groups[:2]
    first_round_speak_up(
        dual_groups=dual_groups,
        members=members,
        cache=cache,
        output_base=output_base,
        pid=pid
    )


def first_round_speak_up(dual_groups, members, cache, output_base, pid) -> dict:
    # try:
    logger.info(f'PID {pid} has {len(dual_groups)} instance to process.')
    for member in members:
        member_id = member.__class__.__name__
        writer = open(
            os.path.join(
                output_base, f'first_round_multiple_responses-{member_id}-{pid}-results.jsonl'), 'w',
            encoding='utf-8')
        for retrieved_group, target_group in tqdm(dual_groups,
                                                  desc=f'PID-{pid}: First round {member_id} is speaking up'):
            record_instance = {
                'member': member_id
            }
            instance, expected_value, raw_assertion, processed_assertion = target_group
            focal_method = instance.focal_method
            test_prefix = instance.test_prefix
            # local_variables = parse_variables(test_case)
            record_instance['id'] = instance.id
            record_instance['focal_method'] = focal_method
            record_instance['test_prefix'] = test_prefix
            record_instance['retrieved_focal_method'] = ''
            record_instance['retrieved_test_case'] = ''
            expected_value_type = 'boolean' if expected_value in [
                'assertTrue', 'assertFalse'] else None
            if retrieved_group is not None:
                # retrieved_instance, retrieved_expected_value, retrieved_raw_assertion, retrieved_processed_assertion = retrieved_group
                retrieved_instance, _, _, _ = retrieved_group
                retrieved_focal_method = retrieved_instance.focal_method
                retrieved_test_case = retrieved_instance.test_case
                # retrieved_test_prefix = retrieved_test_case.replace(retrieved_raw_assertion,
                #                                                     retrieved_processed_assertion)
                record_instance['retrieved_focal_method'] = retrieved_focal_method
                record_instance['retrieved_test_case'] = retrieved_test_case
            else:
                retrieved_focal_method = None
                # retrieved_test_prefix = None
                # retrieved_expected_value = None
                retrieved_test_case = None

            # focal_class_fields = [f.original_string for f in instance.focal_class_fields]
            # focal_class_methods = [m.full_signature for m in instance.focal_class_methods if
            #                        'public' in m.full_signature]
            # test_class_fields = [f.original_string for f in instance.test_class.fields]
            focal_class_fields = [f for f in instance.focal_class_fields]
            focal_class_methods = [m for m in instance.focal_class_methods if
                                   'public' in m]
            test_class_fields = [f for f in instance.test_class_fields]
            start = time.time()
            if expected_value in ['assertTrue', 'assertFalse']:
                cur_responses, probs = member.generate_assertBoolean_multiple(
                    focal_method_name=instance.focal_method_name,
                    focal_method=focal_method,
                    focal_class_fields=focal_class_fields,
                    focal_class_methods=focal_class_methods,
                    test_class_fields=test_class_fields,
                    test_prefix=test_prefix,
                    retrieved_test_case=retrieved_test_case,
                    retrieved_focal_method=retrieved_focal_method,
                    cot_cache=cache,
                    expected_value_type=expected_value_type,
                    actual_value=instance.actual_value,
                    prefix=False
                )
            elif expected_value in ['assertNull', 'assertNotNull']:
                cur_responses, probs  = member.generate_assertNullValue_multiple(
                    focal_method_name=instance.focal_method_name,
                    focal_method=focal_method,
                    focal_class_fields=focal_class_fields,
                    focal_class_methods=focal_class_methods,
                    test_class_fields=test_class_fields,
                    test_prefix=test_prefix,
                    retrieved_test_case=retrieved_test_case,
                    retrieved_focal_method=retrieved_focal_method,
                    cot_cache=cache,
                    expected_value_type=expected_value_type,
                    actual_value=instance.actual_value,
                    prefix=False
                )
            else:
                cur_responses, probs  = member.generate_assertEquals_multiple(
                    focal_method_name=instance.focal_method_name,
                    focal_method=focal_method,
                    focal_class_fields=focal_class_fields,
                    focal_class_methods=focal_class_methods,
                    test_class_fields=test_class_fields,
                    # test_class_methods = test_class_methods,
                    test_prefix=test_prefix,
                    retrieved_test_case=retrieved_test_case,
                    retrieved_focal_method=retrieved_focal_method,
                    # retrieved_test_prefix=retrieved_test_prefix,
                    # retrieved_ground_truth=retrieved_expected_value,
                    cot_cache=cache,
                    expected_value_type=expected_value_type,
                    actual_value=instance.actual_value,
                    prefix=False
                )
            end = time.time()
            duration = end-start
            record_instance['history'] = member.history
            record_instance['responses']= cur_responses
            record_instance['probs'] = probs
            record_instance['duration'] = duration
            writer.write(json.dumps(record_instance,
                                    ensure_ascii=False) + '\n')
        writer.close()


def record_results(num_process: int):
    # First Round

    first_round_naive_result = os.path.join(
        output_base, 'first_round_multiple_responses-NaiveGenerator-results.jsonl')
    first_round_naive_result_formatter = os.path.join(output_base,
                                                      'first_round_multiple_responses-NaiveGenerator-{}-results.jsonl')
    _merge_multiprocessing_record_files(num_process, first_round_naive_result,
                                        first_round_naive_result_formatter)

    first_round_rag_result = os.path.join(
        output_base, 'first_round_multiple_responses-RAGGenerator-results.jsonl')
    first_round_rag_result_formatter = os.path.join(output_base,
                                                    'first_round_multiple_responses-RAGGenerator-{}-results.jsonl')
    _merge_multiprocessing_record_files(num_process, first_round_rag_result,
                                        first_round_rag_result_formatter)

    first_round_rag_result = os.path.join(output_base,
                                          'first_round_multiple_responses-FourStepCoTGenerator-results.jsonl')
    first_round_rag_result_formatter = os.path.join(output_base,
                                                    'first_round_multiple_responses-FourStepCoTGenerator-{}-results.jsonl')
    _merge_multiprocessing_record_files(num_process, first_round_rag_result,
                                        first_round_rag_result_formatter)

    pass


def _merge_multiprocessing_record_files(num_process: int, output_file: str, input_filename_formatter: str):
    with open(output_file, 'w', encoding='utf-8') as writer:
        for pid in range(num_process):
            input_file = input_filename_formatter.format(pid)
            if os.path.exists(input_file):
                with open(input_file, 'r', encoding='utf-8') as reader:
                    for line in reader.readlines():
                        writer.write(line)
                os.remove(input_file)
    pass


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description="Generate the three agents' multi-sample RQ2 outputs.")
    parser.add_argument('--output_base', type=str,
                        default=os.path.join(os.path.dirname(__file__), '../../runs/RQ2/assertmate/run_1/predictions'),
                        help="Target directory for the three multi-sample JSONL files.")
    parser.add_argument('--seed', type=int, default=888, help="Sampling seed.")
    parser.add_argument('--num_process', type=int, default=10, help="Number of worker processes.")
    parser.add_argument('--dataset', type=str, default='defects4j_integration',
                        help="Dataset name (default: defects4j_integration).")
    parser.add_argument('--limit', type=int, default=0,
                        help="Only process the first N instances (0 means all; smoke tests).")
    parser.add_argument('--bug_ids', type=str, default='',
                        help="Comma-separated bug ids to keep (empty means all).")
    parser.add_argument('--backend', choices=['deepseek', 'llama3'],
                        default='deepseek', help="Model backend (default: deepseek).")
    parser.add_argument('--model', type=str, default=None,
                        help="Override the served model name.")
    parser.add_argument('--api', type=str, default=None,
                        help="Override the API base URL.")
    parser.add_argument('--temperature', type=float, default=None,
                        help="Override the reasoning temperature (final multi-sample uses 1.0).")
    args = parser.parse_args()

    random.seed(args.seed)
    ds = dataset_factory(config, args.dataset)
    data = ds.load_retrieval_data(top_k=1)

    if args.bug_ids:
        keep_bugs = set(x.strip() for x in args.bug_ids.split(',') if x.strip())
        data = [group for group in data if group[1][0].bug_id in keep_bugs]
        logger.info(f'Filtered to {len(data)} instances for bug_ids={sorted(keep_bugs)}.')

    if not data or args.num_process < 1:
        parser.error("Expected matching inputs and a positive worker count")
    cache = {}
    output_base = os.path.abspath(args.output_base)
    if not os.path.exists(output_base):
        os.makedirs(output_base, exist_ok=True)

    if args.limit > 0:
        data = data[:args.limit]
    num_process = min(args.num_process, len(data))
    logger.info(f'Backend={args.backend}, seed={args.seed}, '
                f'instances={len(data)}, processes={num_process}.')
    if num_process == 1:
        discussion(data, cache, 0, output_base, args)
    else:
        jobs = []
        for pid in range(num_process):
            chunk = data[pid * len(data) // num_process:(pid + 1) * len(data) // num_process]
            job = multiprocessing.Process(target=discussion, args=(chunk, cache, pid, output_base, args))
            job.start()
            jobs.append(job)
        for job in jobs:
            job.join()
        if any(job.exitcode for job in jobs):
            raise SystemExit("RQ2 candidate generation worker failed")
    record_results(num_process)
