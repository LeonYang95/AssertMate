import sys

from rq3_data import ORACLE, ROOT, ensure_output

sys.path.insert(0, str(ORACLE))
from tqdm import tqdm
from loguru import logger
from dotmap import DotMap
from collections import Counter
import argparse
import pickle
import random
import multiprocessing
import re
import yaml
import json
import os


from agents.base.llm import DeepSeek, Llama3_8B, DeepSeek33B, QwQ32B
from utils.file import load_jsonl_file_as_dict
from utils.postprocessing import extract_assertion_from_response
from agents.Judge import Judge
from agents.Generator_Impls import NaiveGenerator, RAGGenerator, FourStepCoTGenerator

code_base = str(ORACLE)
with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
    config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))

output_base = None

# 做character名字映射
generator2role = {
    'RAGGenerator': 'Alice',
    'NaiveGenerator': 'Bob',
    'FourStepCoTGenerator': 'Charlie'
}
role2generator = dict([(v, k) for k, v in generator2role.items()])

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


def summary_results(ids, response_dict):
    # global accuracy_results, correct_by_member, id, expected_value, member
    naive_results = response_dict['naive']
    rag_results = response_dict['rag']
    fscot_results = response_dict['fscot']
    accuracy_results = {}
    correct_by_member = {}
    for id in ids:
        if id not in accuracy_results.keys():
            accuracy_results[id] = {
                "members_corrected": [],
                'type': '',
                'unanimous': False
            }
        # specify output instances for each strategy
        naive_result = naive_results[id]
        rag_result = rag_results[id]
        fscot_result = fscot_results[id]

        # make sure all the instances are in the same page.
        assert naive_result['expected_value'] == rag_result['expected_value'] == fscot_result['expected_value']
        expected_value = re.sub(r'\s+', '', naive_result['expected_value'])

        if expected_value in ['assertTrue', 'assertFalse']:
            accuracy_results[id]['type'] = 'assertBoolean'
        elif expected_value in ['assertNull', 'assertNotNull']:
            accuracy_results[id]['type'] = 'assertNullValues'
        else:
            accuracy_results[id]['type'] = 'assertEquals'

        # extract assertions
        naive_response = extract_assertion_from_response(
            naive_result['responses'][0])
        rag_response = extract_assertion_from_response(
            rag_result['responses'][0])
        fscot_response = extract_assertion_from_response(
            fscot_result['responses'][0])
        res_set = set(
            [x for x in [naive_response, rag_response, fscot_response] if x != ''])
        if len(res_set) == 1:
            accuracy_results[id]['unanimous'] = True
        # check if the expected value is in the response
        for m, response in zip(['Naive', 'RAG', 'FSCoT'], [naive_response, rag_response, fscot_response]):
            if m not in correct_by_member.keys():
                correct_by_member[m] = {'all': set(),
                                        'assertEquals': set(),
                                        'assertBoolean': set(),
                                        'assertNullValues': set()}

            if expected_value in response:
                accuracy_results[id]['members_corrected'].append(m)
                correct_by_member[m]['all'].add(id)
                if expected_value in ['assertTrue', 'assertFalse']:
                    correct_by_member[m]['assertBoolean'].add(id)
                elif expected_value in ['assertNull', 'assertNotNull']:
                    correct_by_member[m]['assertNullValues'].add(id)
                else:
                    correct_by_member[m]['assertEquals'].add(id)

            else:
                if (expected_value == 'true' and 'assertTrue' in response) or (
                        expected_value == 'false' and 'assertFalse' in response):
                    accuracy_results[id]['members_corrected'].append(m)
                    correct_by_member[m]['all'].add(id)
                    if expected_value in ['assertTrue', 'assertFalse']:
                        correct_by_member[m]['assertBoolean'].add(id)
                    elif expected_value in ['assertNull', 'assertNotNull']:
                        correct_by_member[m]['assertNullValues'].add(id)
                    else:
                        correct_by_member[m]['assertEquals'].add(id)
                        pass
                    pass
                pass
            pass
        pass
    return accuracy_results, correct_by_member


def debate(data, pid, output_base, args):
    debate_model = build_model(args)
    output_file = os.path.join(output_base,'debate_final-{}-results.jsonl'.format(pid))
    members = [
        NaiveGenerator(debate_model),
        RAGGenerator(debate_model),
        FourStepCoTGenerator(debate_model)
    ]
    if debug:
        data = data[:10]
    record_instances = []
    for one_instance in tqdm(data, desc='PID {} Debating'.format(pid)):
        id, focal_method, test_prefix, expected_value, arguments, confidences, history = one_instance
        statements = dict([
            (m, extract_assertion_from_response(r, normalize=True))  for m, r in arguments.items()
        ])

        arguments = {
            'Alice': arguments['Alice'].replace('\n',' ').replace("```java",'`').replace("```",'`'),
            'Bob': arguments['Bob'].replace('\n',' ').replace("```java",'`').replace("```",'`'),
            'Charlie': arguments['Charlie'].replace('\n',' ').replace("```java",'`').replace("```",'`'),
        }

        # 记录数据
        record_instance = {}
        record_instance['id'] = id
        record_instance['focal_method'] = focal_method
        record_instance['test_prefix'] = test_prefix

        if expected_value in ['assertTrue','assertFalse','assertNull','assertNotNull']:
            response_prefix = 'The assertion should be:\n```java\nassert'
            pass
        else:
            response_prefix = 'The assertion should be:\n```java\nassertEquals('
            pass

        round = 0
        max_round = 2
        # Debate
        while True:
            if round > max_round:
                if debug:
                    logger.debug(f'{id} finished debating.')
                break
            for member in members:
                member_name = member.__class__.__name__
                member_opinion = statements[generator2role[member_name]]

                # 记录历史
                member.update_history(history[member_name])

                # 筛选除当前member之外的的和当前member持有不同意见的 member-opinion dict
                others_statements = dict([
                    (role, statements[role]) for role in ['Alice', 'Bob', 'Charlie'] if role != generator2role[member_name] and statements[role] != member_opinion
                ])
                others_arguments = dict([
                    (role, arguments[role]) for role in ['Alice', 'Bob', 'Charlie'] if role != generator2role[member_name]
                ])
                others_probs = dict([
                    (role, confidences[role]) for role in ['Alice', 'Bob', 'Charlie'] if role != generator2role[member_name]
                ])
                if debug: 
                    logger.debug(f"I am {generator2role[member_name]} and my opinion is {member_opinion}")
                    logger.debug(f"Others' opinions:{others_statements}")

                check_set = set(others_statements.values())

                if len(check_set) == 1:
                    # 如果另外两个agent达成一致，当前agent和另外任意一个进行debate，other opinions有一条冗余数据，删除置信度低的结果
                    if debug: logger.debug('Same opinion found, reducing to one.')
                    max_confidence_answer = [k for k, _ in sorted(others_probs.items(), key =lambda x:x[1], reverse=True)][0]
                    others_arguments = {
                        max_confidence_answer:others_arguments[max_confidence_answer]
                    }
                    others_probs = {
                        max_confidence_answer:others_probs[max_confidence_answer]
                    }
                else:
                    # 另外两个agent没有达成一致，当前agent和另外两个进行debate， other opinions 字典不需要进行修改
                    pass
                
                if debug: logger.debug('Refining.')
                response, prob = member.debate_with_others_with_confidence(
                    focal_method=focal_method,
                    test_prefix=test_prefix,
                    answer = statements[generator2role[member_name]],
                    other_probs = others_probs,
                    opinion=member_opinion,
                    other_opinions=others_arguments,
                    response_prefix = response_prefix
                )
                refined_opinion = extract_assertion_from_response(response, True)

                if debug: 
                    logger.debug(f"After refinement, my opinion is: {refined_opinion}")
                

                # 更新statements, arguments
                statements[generator2role[member_name]
                        ] = refined_opinion
                arguments[generator2role[member_name]] = response
                confidences[generator2role[member_name]] =prob
                record_instance[member_name] = {
                    'history':pickle.loads(pickle.dumps(member.history)),
                    'last_response':response,
                    'prob':prob
                }
                member.clear_history()

                # 判断是否达到一致，或者已经达到了上限的轮次：
                if len(set(statements.values())) == 1:
                    # 如果达到一致，那么在record_instance中添加字段表明已经达成一致，并且控制round超过上限，终止外层循环。
                    record_instance['unanimous_conclusion'] = extract_assertion_from_response(response, False)
                    record_instance['rounds'] = round
                    round += 99999 
                    break
            round +=1

        if 'unanimous_conclusion' not in record_instance:
            max_prob_role, _ = sorted(confidences.items(), key=lambda x: x[1]).pop()
            record_instance['unanimous_conclusion'] = extract_assertion_from_response(arguments[max_prob_role])
            record_instance['rounds'] = round
            pass
        else:
            pass

        # 记录数据
        record_instances.append(pickle.loads(pickle.dumps(record_instance)))
    with open(output_file,'w',encoding='utf-8') as writer:
        for record in record_instances:
            writer.write(json.dumps(record, ensure_ascii=False) + '\n')
    if debug: logger.debug('Process {} done.'.format(pid))
    

def record_results(num_process: int):
    final_file = os.path.join(
        output_base, 'debate_multiple-final-results.jsonl')
    formatter = os.path.join(output_base,
                             'debate_final-{}-results.jsonl')
    _merge_multiprocessing_record_files(num_process, final_file,
                                        formatter)
    pass


def _merge_multiprocessing_record_files(num_process: int, output_file: str, input_filename_formatter: str):
    with open(output_file, 'w', encoding='utf-8') as writer:
        for pid in range(num_process):
            input_file = input_filename_formatter.format(pid)
            with open(input_file, 'r', encoding='utf-8') as reader:
                for line in reader:
                    writer.write(line)
            os.remove(input_file)
    pass


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Run multi-sample Debate on one run directory.")
    parser.add_argument('--input_base', help="RQ1 candidate directory (defaults to output_base)")
    parser.add_argument('--output_base', default=str(ROOT / 'runs/RQ3/run_1'),
                        help="Directory receiving the debate predictions.")
    parser.add_argument('--limit', type=int, default=0, help='First N RQ1 IDs, 0 for all')
    parser.add_argument('--seed', type=int, default=888, help="Random seed.")
    parser.add_argument('--backend', choices=['deepseek', 'llama3', 'deepseek33b', 'qwq32b'],
                        default='deepseek', help="Model backend (default: deepseek).")
    parser.add_argument('--model', type=str, default=None,
                        help="Override the served model name for the selected backend.")
    parser.add_argument('--api', type=str, default=None,
                        help="Override the API base URL for the selected backend.")
    parser.add_argument('--temperature', type=float, default=None,
                        help="Override the decoding temperature.")
    parser.add_argument('--num_process', type=int, default=10,
                        help="Number of worker processes.")
    args = parser.parse_args()

    if args.num_process < 1 or args.limit < 0:
        parser.error('Use a positive --num_process and nonnegative --limit')
    random.seed(args.seed)
    output_base = str(ensure_output(args.output_base))
    os.makedirs(output_base, exist_ok=True)
    input_base = args.input_base or output_base

    a = load_jsonl_file_as_dict(
        os.path.join(input_base, 'first_round_multiple_responses-NaiveGenerator-results.jsonl'))
    b = load_jsonl_file_as_dict(os.path.join(
        input_base, 'first_round_multiple_responses-RAGGenerator-results.jsonl'))
    c = load_jsonl_file_as_dict(
        os.path.join(input_base, 'first_round_multiple_responses-FourStepCoTGenerator-results.jsonl'))
    if not a or a.keys() != b.keys() or a.keys() != c.keys():
        raise ValueError('RQ1 candidate files must contain the same set of IDs')
    all_ids = sorted(a)[:args.limit] if args.limit else list(a.keys())
    accuracy_results, _ = summary_results(
        all_ids, {'naive': a, 'rag': b, 'fscot': c})

    data = []
    agreed = 0
    for id, record in accuracy_results.items():
        if False and (len(record['members_corrected']) == 3 or record['unanimous']):
            agreed += 1
        else:
            naive_result = a[id]
            rag_result = b[id]
            fscot_result = c[id]
            expected_value = naive_result['expected_value']
            focal_method = naive_result['focal_method']
            test_prefix = naive_result['test_prefix']

            # 对各自的结果首先进行rerank，更新出置信度最高的结果
            naive_result_reranked_indexes = [index for index, value in sorted(enumerate(naive_result['probs']), key=lambda x: x[1], reverse=True)]
            rag_result_reranked_indexes = [index for index, value in sorted(enumerate(rag_result['probs']), key=lambda x: x[1], reverse=True)]
            fscot_result_reranked_indexes = [index for index, value in sorted(enumerate(fscot_result['probs']), key=lambda x: x[1], reverse=True)]
            
            naive_result['response'] = naive_result['responses'][naive_result_reranked_indexes[0]]
            rag_result['response'] = rag_result['responses'][rag_result_reranked_indexes[0]]
            fscot_result['response'] = fscot_result['responses'][fscot_result_reranked_indexes[0]]
            
            naive_result['prob'] = naive_result['probs'][naive_result_reranked_indexes[0]]
            rag_result['prob'] = rag_result['probs'][rag_result_reranked_indexes[0]]
            fscot_result['prob'] = fscot_result['probs'][fscot_result_reranked_indexes[0]]
            
            arguments = {
                'Alice': rag_result['response'],
                'Bob': naive_result['response'], 
                'Charlie': fscot_result['response'],
            }

            confidence_scores = {
                'Alice': rag_result['prob'],
                'Bob': naive_result['prob'],
                'Charlie': fscot_result['prob'],
            }

            history = {
                'RAGGenerator': rag_result['history'],
                'NaiveGenerator': naive_result['history'],
                'FourStepCoTGenerator': fscot_result['history']
            }
            data.append(pickle.loads(pickle.dumps(
                [id, focal_method, test_prefix,
                        naive_result['expected_value'], arguments, confidence_scores, history]
            )))
            pass
    print(f'Agreed: {agreed}, Disagreed: {len(data)}.')
    num_process = min(args.num_process, len(data))
    if num_process == 1:
        debate(data, 0, output_base, args)
    else:
        jobs = []
        for pid in range(num_process):
            chunk = data[pid * len(data) // num_process:(pid + 1) * len(data) // num_process]
            job = multiprocessing.Process(target=debate, args=(chunk, pid, output_base, args))
            job.start()
            jobs.append(job)
        for job in jobs:
            job.join()
        if any(job.exitcode for job in jobs):
            raise RuntimeError(f"Worker exit codes: {[job.exitcode for job in jobs]}")
    record_results(num_process)
