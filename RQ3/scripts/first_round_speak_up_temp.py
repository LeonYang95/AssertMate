"""First-round speak-up generation with a configurable decoding temperature.

This is a copy of ``scripts/first_round_speak_up_new.py`` intended for
repeated-run experiments.  The original script keeps the decoding temperature
from ``config/basic_config.yaml`` (0.0 by default), so independent runs produce
identical single-sample assertions.  This script lets you set
``--temperature 1.0`` (or any other value) so that the CGA/RAGA/CoTA single
agents can be repeated with genuinely different outputs.

Usage (from the repository root):

    python3 RQ3/scripts/first_round_speak_up_temp.py \
        --output_base runs/RQ3/run_1 \
        --seed 888 --temperature 1.0 --num_process 10

Output files have the same schema/names as ``first_round_speak_up_new.py``:

    <output_base>/first_round_speak_up-NaiveGenerator-results.jsonl
    <output_base>/first_round_speak_up-RAGGenerator-results.jsonl
    <output_base>/first_round_speak_up-FourStepCoTGenerator-results.jsonl
"""

import sys

from rq3_data import ORACLE, ROOT, ensure_output

sys.path.insert(0, str(ORACLE))
import os
import argparse
from dotmap import DotMap
import json
import random
from tqdm import tqdm
from loguru import logger
from agents.Generator_Impls import NaiveGenerator, RAGGenerator, FourStepCoTGenerator
from agents.base.llm import DeepSeek, Llama3_8B, DeepSeek33B, QwQ32B
from data.base.dataset_factory import dataset_factory
import yaml
import multiprocessing
import pickle

code_base = str(ORACLE)
with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
    config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))

# if debugging mode.
debug = False


def build_model(args):
    """Instantiate the configured backend after applying CLI overrides."""
    backend = args.backend
    config[backend].seed = args.seed
    if args.temperature is not None:
        config[backend].temperature = args.temperature
    if args.model:
        config[backend].model = args.model
    if args.api:
        config[backend].api = args.api

    if backend == 'deepseek':
        return DeepSeek(config)
    if backend == 'llama3':
        return Llama3_8B(config)
    if backend == 'deepseek33b':
        return DeepSeek33B(config)
    if backend == 'qwq32b':
        return QwQ32B(config)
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
        dual_groups = dual_groups[:10]
    first_round_speak_up(
        dual_groups=dual_groups,
        members=members,
        cache=cache,
        output_base=output_base,
        pid=pid
    )


def first_round_speak_up(dual_groups, members, cache, output_base, pid) -> dict:
    logger.info(f'PID {pid} has {len(dual_groups)} instance to process.')
    responses = {}
    for member in members:
        member_id = member.__class__.__name__
        responses[member_id] = {}
        writer = open(
            os.path.join(
                output_base, f'first_round_speak_up-{member_id}-{pid}-results.jsonl'), 'w',
            encoding='utf-8')
        for retrieved_group, target_group in tqdm(dual_groups,
                                                  desc=f'PID-{pid}: First round {member_id} is speaking up'):
            record_instance = {
                'member': member_id
            }
            instance, expected_value, raw_assertion, processed_assertion = target_group
            focal_method = instance.focal_method
            test_prefix = instance.test_prefix
            record_instance['id'] = instance.id
            record_instance['focal_method'] = focal_method
            record_instance['test_prefix'] = test_prefix
            record_instance['retrieved_focal_method'] = ''
            record_instance['retrieved_test_case'] = ''
            expected_value_type = 'boolean' if expected_value in [
                'assertTrue', 'assertFalse'] else None
            if retrieved_group is not None:
                retrieved_instance, _, _, _ = retrieved_group
                retrieved_focal_method = retrieved_instance.focal_method
                retrieved_test_case = retrieved_instance.test_case
                record_instance['retrieved_focal_method'] = retrieved_focal_method
                record_instance['retrieved_test_case'] = retrieved_test_case
            else:
                retrieved_focal_method = None
                retrieved_test_case = None

            focal_class_fields = [f for f in instance.focal_class_fields]
            focal_class_methods = [m for m in instance.focal_class_methods if
                                   'public' in m]
            test_class_fields = [f for f in instance.test_class_fields]
            if expected_value in ['assertTrue', 'assertFalse']:
                response = member.generate_assertBoolean(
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
                response = member.generate_assertNullValue(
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
                response = member.generate_assertEquals(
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
            record_instance['history'] = member.history

            writer.write(json.dumps(record_instance,
                                    ensure_ascii=False) + '\n')
            responses[member_id][instance.id] = pickle.loads(
                pickle.dumps(member.history))
        writer.close()
    return responses


def record_results(num_process: int, output_base: str):
    first_round_naive_result = os.path.join(
        output_base, 'first_round_speak_up-NaiveGenerator-results.jsonl')
    first_round_naive_result_formatter = os.path.join(output_base,
                                                      'first_round_speak_up-NaiveGenerator-{}-results.jsonl')
    _merge_multiprocessing_record_files(num_process, first_round_naive_result,
                                        first_round_naive_result_formatter)

    first_round_rag_result = os.path.join(
        output_base, 'first_round_speak_up-RAGGenerator-results.jsonl')
    first_round_rag_result_formatter = os.path.join(output_base,
                                                    'first_round_speak_up-RAGGenerator-{}-results.jsonl')
    _merge_multiprocessing_record_files(num_process, first_round_rag_result,
                                        first_round_rag_result_formatter)

    first_round_cot_result = os.path.join(output_base,
                                          'first_round_speak_up-FourStepCoTGenerator-results.jsonl')
    first_round_cot_result_formatter = os.path.join(output_base,
                                                    'first_round_speak_up-FourStepCoTGenerator-{}-results.jsonl')
    _merge_multiprocessing_record_files(num_process, first_round_cot_result,
                                        first_round_cot_result_formatter)


def _merge_multiprocessing_record_files(num_process: int, output_file: str, input_filename_formatter: str):
    with open(output_file, 'w', encoding='utf-8') as writer:
        for pid in range(num_process):
            input_file = input_filename_formatter.format(pid)
            with open(input_file, 'r', encoding='utf-8') as reader:
                for line in reader:
                    writer.write(line)
            os.remove(input_file)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description="Run first_round_speak_up generation with a configurable temperature.")
    parser.add_argument(
        '--output_base',
        type=str,
        default=str(ROOT / 'runs/RQ3/run_1'),
        help="Target directory to save generated JSONL files."
    )
    parser.add_argument('--num_process', type=int, default=10, help="Number of worker processes.")
    parser.add_argument('--seed', type=int, default=888, help="Random seed.")
    parser.add_argument('--temperature', type=float, default=1.0,
                        help="Decoding temperature (default: 1.0).")
    parser.add_argument('--backend', choices=['deepseek', 'llama3', 'deepseek33b', 'qwq32b'],
                        default='deepseek', help="Model backend (default: deepseek).")
    parser.add_argument('--model', type=str, default=None,
                        help="Override the served model name for the selected backend.")
    parser.add_argument('--api', type=str, default=None,
                        help="Override the API base URL for the selected backend.")
    parser.add_argument('--dataset', type=str, default='defects4j',
                        help="Dataset name passed to dataset_factory (default: defects4j).")
    parser.add_argument('--limit', type=int, default=0,
                        help="Only process the first N instances (0 means all; useful for smoke tests).")
    args = parser.parse_args()

    if args.num_process < 1 or args.limit < 0:
        parser.error('Use a positive --num_process and nonnegative --limit')
    random.seed(args.seed)

    ds = dataset_factory(config, args.dataset)
    data = ds.load_retrieval_data(top_k=1)

    del ds
    if args.limit:
        data = data[:args.limit]
    if not data:
        raise ValueError("Expected a nonempty Defects4J dataset")
    random.shuffle(data)

    output_base = str(ensure_output(args.output_base))
    if not os.path.exists(output_base):
        os.makedirs(output_base, exist_ok=True)

    num_process = min(args.num_process, len(data))
    logger.info(f'Backend={args.backend}, temperature={args.temperature}, '
                f'seed={args.seed}, instances={len(data)}, processes={num_process}.')
    if num_process == 1:
        discussion(data, {}, 0, output_base, args)
    else:
        jobs = []
        for pid in range(num_process):
            chunk = data[pid * len(data) // num_process:(pid + 1) * len(data) // num_process]
            job = multiprocessing.Process(target=discussion, args=(chunk, {}, pid, output_base, args))
            job.start()
            jobs.append(job)
        for job in jobs:
            job.join()
        if any(job.exitcode for job in jobs):
            raise RuntimeError(f"Worker exit codes: {[job.exitcode for job in jobs]}")
    record_results(num_process, output_base)
