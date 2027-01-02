import sys

import os
import argparse
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))
from dotmap import DotMap
import json
import time
import random
from tqdm import tqdm
from loguru import logger
from collections import Counter
from agents.Generator_Impls import NaiveGenerator, RAGGenerator, FourStepCoTGenerator
from agents.base.llm import DeepSeek, Llama3_8B
from utils.java_parsers import parse_variables, parse_branches, parse_method_invocations
from data.base.dataset_factory import dataset_factory
import yaml
import multiprocessing
import pickle

random.seed(888)

code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))
with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
    config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))
def discussion(dual_groups, cache, pid, output_base, seed):
    random.seed(seed)
    config.deepseek.seed = seed
    model = DeepSeek(config)
    members = [
        NaiveGenerator(model),
        # CoTGenerator(model),
        RAGGenerator(model),
        # AutoCoTGenerator(model),
        FourStepCoTGenerator(model)
    ]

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
    parser = argparse.ArgumentParser(description="Generate three sets of RQ1 assertion candidates")
    parser.add_argument("output_dir", help="Absolute path or path relative to AssertMate")
    parser.add_argument("--num_process", type=int, default=10)
    parser.add_argument("--seed", type=int, default=888)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    if args.num_process < 1 or args.limit < 0:
        parser.error("Use a positive worker count and a nonnegative limit")
    output_base = os.path.join(code_base, args.output_dir)
    os.makedirs(output_base, exist_ok=True)
    ds = dataset_factory(config, "defects4j")
    data = ds.load_retrieval_data(top_k=1)
    del ds
    if args.limit:
        data = data[:args.limit]
    if not data:
        raise ValueError("Expected a nonempty Defects4J dataset")
    cache = {}
    num_process = min(args.num_process, len(data))
    if num_process == 1:
        discussion(data, cache, 0, output_base, args.seed)
    else:
        jobs = []
        for pid in range(num_process):
            chunk = data[pid * len(data) // num_process:(pid + 1) * len(data) // num_process]
            job = multiprocessing.Process(target=discussion,
                                          args=(chunk, cache, pid, output_base, args.seed))
            job.start()
            jobs.append(job)
        for job in jobs:
            job.join()
        if any(job.exitcode for job in jobs):
            raise SystemExit("Candidate generation worker failed")
    record_results(num_process)
