import sys

import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))
import argparse
import json
import yaml
import re
import multiprocessing
import random
import pickle
from dotmap import DotMap
from tqdm import tqdm
from agents.Generator_Impls import NaiveGenerator, RAGGenerator, FourStepCoTGenerator
from agents.base.llm import DeepSeek, Llama3_8B, DeepSeek33B, QwQ32B
from agents.Judge import Judge
from utils.postprocessing import extract_assertion_from_response
from utils.file import load_jsonl_file_as_dict

code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))
with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
    config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))

output_base = None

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
            naive_result['responses'][0]) if naive_result['responses'] else ''
        rag_response = extract_assertion_from_response(
            rag_result['responses'][0]) if rag_result['responses'] else ''
        fscot_response = extract_assertion_from_response(
            fscot_result['responses'][0]) if fscot_result['responses'] else ''
        
        res_set = set([x for x in [naive_response, rag_response, fscot_response] if x != ''])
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


def verdict(data, pid, output_base, judge_model):
    records = []
    summarizer = Judge(judge_model)
    writer = open(os.path.join(
        output_base, f'verdict_final-multiple-{pid}-results.jsonl'), 'w', encoding='utf-8')
    # data.append((id, focal_method, test_prefix, naive_result['expected_value'], statements, history))
    for group in tqdm(data, desc='Verdicting'):
        id, focal_method, test_prefix, expected_value, statements, confidence_scores,history = group
        record_json = {
            'id': id,
            'focal_method': focal_method,
            'test_prefix': test_prefix,
            'statements': statements,
            'confidences': confidence_scores,
        }

        response = summarizer.verdict_with_confidence_score(
            focal_method=focal_method,
            test_prefix=test_prefix,
            member_response=statements,
            confidences=confidence_scores,
            expected_value=expected_value
        )
        # response = summarizer.verdict(
        #     focal_method=focal_method,
        #     test_prefix=test_prefix,
        #     member_response=statements,
        #     confidences=confidence_scores,
        #     expected_value=expected_value
        # )

        record_json['response'] = response
        record_json['history'] = summarizer.history
        records.append(pickle.loads(pickle.dumps(record_json)))
        writer.write(json.dumps(record_json, ensure_ascii=False)+'\n')

    return records


def discussion(data, pid, output_base, args):
    if debug:
        data = data[:10]
    verdict(data, pid, output_base, build_model(args))


def record_results(num_process: int):
    # final_file = os.path.join(
    #     output_base, 'verdict_final-multiple-results-individual-reranked.jsonl')
    final_file = os.path.join(
        output_base, 'verdict_final-multiple-results-with-confidence-individual-reranked.jsonl')
    formatter = os.path.join(output_base,
                             'verdict_final-multiple-{}-results.jsonl')
    _merge_multiprocessing_record_files(num_process, final_file,
                                        formatter)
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
        description="Run the AVC/ActVCon verdict step on one multi-sample run directory.")
    parser.add_argument('--output_base', type=str,
                        default=os.path.join(code_base, '../RQ1/results/rerun'),
                        help="Directory containing first_round_multiple_responses-* and receiving verdict output.")
    parser.add_argument('--seed', type=int, default=888, help="Random seed.")
    parser.add_argument('--backend', choices=['deepseek', 'llama3', 'deepseek33b', 'qwq32b'],
                        default='deepseek', help="Model backend (default: deepseek).")
    parser.add_argument('--model', type=str, default=None,
                        help="Override the served model name for the selected backend.")
    parser.add_argument('--api', type=str, default=None,
                        help="Override the API base URL for the selected backend.")
    parser.add_argument('--temperature', type=float, default=None,
                        help="Override the decoding temperature.")
    parser.add_argument('--num_process', type=int, default=10, help="Number of worker processes.")
    parser.add_argument('--dataset', choices=('defects4j', 'defects4j_integration'), default='defects4j')
    args = parser.parse_args()

    random.seed(args.seed)
    output_base = os.path.abspath(args.output_base)
    num_process = args.num_process

    a = load_jsonl_file_as_dict(
        os.path.join(output_base, 'first_round_multiple_responses-NaiveGenerator-results.jsonl'), dataset=args.dataset)
    b = load_jsonl_file_as_dict(os.path.join(
        output_base, 'first_round_multiple_responses-RAGGenerator-results.jsonl'), dataset=args.dataset)
    c = load_jsonl_file_as_dict(
        os.path.join(output_base, 'first_round_multiple_responses-FourStepCoTGenerator-results.jsonl'), dataset=args.dataset)
    if not a or a.keys() != b.keys() or a.keys() != c.keys():
        raise ValueError("Expected three nonempty files with the same instance IDs")
    all_ids = list(a.keys())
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

            # Rerank Step
            for result in [naive_result, rag_result, fscot_result]:
                responses = result['responses'][:5]
                probs = result['probs'][:5]
                reranked_index = [index for index, prob in sorted(enumerate(probs), key=lambda x:x[1], reverse=True)]
                for index in reranked_index:
                    r, p = responses[index],probs[index]
                    if '<expected_value>' in extract_assertion_from_response(r):
                        continue
                    else:
                        result['responses']=[r]
                        result['probs']=[p]
                        break

            # all_responses  =[]
            # for result in [naive_result, rag_result, fscot_result]:
            #     responses = result['responses']
            #     probs = result['probs']
            #     for (response,prob) in zip(responses, probs):
            #         if '<expected_value>' in extract_assertion_from_response(response):
            #             continue
            #         all_responses.append( (response,prob) )
            # reranked_responses =[(r,p) for (r,p) in sorted(all_responses, key=lambda x:x[1], reverse=True)]

            # rag_result['responses'] = [reranked_responses[0][0]]
            # naive_result['responses'] = [reranked_responses[1][0]]
            # fscot_result['responses'] = [reranked_responses[2][0]]
            # rag_result['probs']=[reranked_responses[0][1]]
            # naive_result['probs']=[reranked_responses[1][1]]
            # fscot_result['probs']=[reranked_responses[2][1]]


            # if expected_value in ['assertTrue','assertFalse','assertNull','assertNotNull']:
            #     continue

            focal_method = naive_result['focal_method']
            test_prefix = naive_result['test_prefix']
            statements = {
                'Alice': extract_assertion_from_response(rag_result['responses'][0], normalize=False) if rag_result['responses'] else '',
                'Bob': extract_assertion_from_response(naive_result['responses'][0], normalize=False) if naive_result['responses'] else '',
                'Charlie': extract_assertion_from_response(fscot_result['responses'][0], normalize=False) if fscot_result['responses'] else '',
            
                # 'Bob': naive_result['history'][-1]['content'],
                # 'Charlie': fscot_result['history'][-1]['content'] + '\n' + fscot_result['history'][-3]['content']
            }
            confidence_scores = {
                'Alice':rag_result['probs'][0] if rag_result['probs'] else 0,
                'Bob':naive_result['probs'][0] if naive_result['probs'] else 0,
                'Charlie':fscot_result['probs'][0] if fscot_result['probs'] else 0
            }
            
            history = {
                'RAGGenerator': rag_result['history'],
                'NaiveGenerator': naive_result['history'],
                'FourStepCoTGenerator': fscot_result['history']
            }
            data.append(pickle.loads(pickle.dumps(
                [id, focal_method, test_prefix,
                        naive_result['expected_value'], statements,confidence_scores, history]
            )))
            pass
    print(f'Agreed: {agreed}, Disagreed: {len(data)}.')
    if num_process < 1:
        parser.error("--num_process must be positive")
    num_process = min(num_process, len(data))
    chunks = [data[i * len(data) // num_process:(i + 1) * len(data) // num_process]
              for i in range(num_process)]
    if num_process == 1:
        discussion(data, 0, output_base, args)
    else:
        jobs = [multiprocessing.Process(target=discussion, args=(chunk, i, output_base, args))
                for i, chunk in enumerate(chunks)]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join()
        if any(job.exitcode for job in jobs):
            raise SystemExit("Judge worker failed")
    record_results(num_process)
