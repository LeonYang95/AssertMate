import sys

sys.path.extend(['.', '..'])
import os
import json
import yaml
import re
import multiprocessing
import random
import pickle
from dotmap import DotMap
from tqdm import tqdm
from agents.Generator_Impls import NaiveGenerator, RAGGenerator, FourStepCoTGenerator
from agents.base.llm import DeepSeek, Phind
from agents.Judge import Summarizer
from utils.postprocessing import extract_assertion_from_response
from utils.file import load_jsonl_file_as_dict



random.seed(888)

code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../'))
with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
    config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))
deepseek_model = DeepSeek(config)
phind_model = Phind(config)

# if debugging mode.
debug = False
output_base = os.path.join(code_base, '../RQ1/results/logprobs_defects4j')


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
            naive_result['history'][-1]['content'])
        rag_response = extract_assertion_from_response(
            rag_result['history'][-1]['content'])
        fscot_response = extract_assertion_from_response(
            fscot_result['history'][-1]['content'])
        res_set = set([naive_response, rag_response, fscot_response])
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


def differential_analysis(data, pid, output_base):
    global debug
    records = []
    summarizer = Summarizer(phind_model)
    writer = open(os.path.join(
        output_base, f'differential_based_checklist-{pid}-results.jsonl'), 'w', encoding='utf-8')
    # data.append((id, focal_method, test_prefix, naive_result['expected_value'], statements, history))
    for group in tqdm(data, desc='Analyzing Differences'):
        id, focal_method, test_prefix, expected_value, statements, history = group
        record_json = {
            'id': id,
            'focal_method': focal_method,
            'test_prefix': test_prefix,
            'statements': statements
        }
        checklist = summarizer.analyze_differences_and_summarize_checklist(
            focal_method=focal_method,
            test_prefix=test_prefix,
            member_response=statements,
            expected_value=expected_value
        )
        record_json['response'] = checklist
        record_json['history'] = summarizer.history
        records.append(pickle.loads(pickle.dumps(record_json)))
        writer.write(json.dumps(record_json, ensure_ascii=False)+'\n')

    return records


def discussion(data, checklist, pid, output_base):
    global debug
    members = [
        NaiveGenerator(deepseek_model),
        # CoTGenerator(deepseek_model),
        RAGGenerator(deepseek_model),
        # AutoCoTGenerator(deepseek_model),
        FourStepCoTGenerator(deepseek_model)
    ]

    if debug:
        data = data[:10]
        checklist = checklist[:10]

    if checklist is None: checklist = differential_analysis(data, pid, output_base)
    
    assert len(checklist) == len(data) and all(
        [ck['id'] == d[0] for d, ck in zip(data, checklist)])

    record = {}
    for member in members:
        member_id = member.__class__.__name__
        writer = open(os.path.join(output_base, f'differential_based_refine-{member_id}-results-{pid}.jsonl'), 'w',
                      encoding='utf-8')
        if member_id not in record.keys():
            record[member_id] = {}
        for instance, guide in tqdm(zip(data, checklist), desc=f'{member_id} is refining',total=len(data)):
            id, focal_method, test_prefix, expected_value, statements, history = instance

            refined_answer = member.differential_based_refine(
                guide=guide['response'],
                history=history,
                expected_value = expected_value
            )
            writer.write(json.dumps({
                'id': id,
                'focal_method': focal_method,
                'test_prefix': test_prefix,
                'expected_value': expected_value,
                'debated_answer': refined_answer,
                'history': pickle.loads(pickle.dumps(member.history)),
            }, ensure_ascii=False) + '\n')
        writer.close()


def record_results(num_process: int):
    # final_file = os.path.join(
    #     output_base, 'differential_based_checklist-results.jsonl')
    # formatter = os.path.join(output_base,
    #                          'differential_based_checklist-{}-results.jsonl')
    # _merge_multiprocessing_record_files(num_process, final_file,
    #                                     formatter)

    final_file = os.path.join(
        output_base, 'differential_based_refine-NaiveGenerator-results.jsonl')
    formatter = os.path.join(
        output_base, 'differential_based_refine-NaiveGenerator-results-{}.jsonl')
    _merge_multiprocessing_record_files(num_process, final_file, formatter)

    final_file = os.path.join(
        output_base, 'differential_based_refine-RAGGenerator-results.jsonl')
    formatter = os.path.join(
        output_base, 'differential_based_refine-RAGGenerator-results-{}.jsonl')
    _merge_multiprocessing_record_files(num_process, final_file, formatter)

    final_file = os.path.join(
        output_base, 'differential_based_refine-FourStepCoTGenerator-results.jsonl')
    formatter = os.path.join(
        output_base, 'differential_based_refine-FourStepCoTGenerator-results-{}.jsonl')
    _merge_multiprocessing_record_files(num_process, final_file, formatter)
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
    a = load_jsonl_file_as_dict(
        os.path.join(output_base, 'no_judge-first_round_speak_up-NaiveGenerator-results.jsonl'))
    b = load_jsonl_file_as_dict(os.path.join(
        output_base, 'no_judge-first_round_speak_up-RAGGenerator-results.jsonl'))
    c = load_jsonl_file_as_dict(
        os.path.join(output_base, 'no_judge-first_round_speak_up-FourStepCoTGenerator-results.jsonl'))
    assert len(a) == len(b) == len(c)
    all_ids = list(a.keys())
    accuracy_results, _ = summary_results(
        all_ids, {'naive': a, 'rag': b, 'fscot': c})

    data = []
    agreed = 0
    for id, record in accuracy_results.items():
        if len(record['members_corrected']) == 3 or record['unanimous']:
            agreed += 1
        else:
            naive_result = a[id]
            rag_result = b[id]
            fscot_result = c[id]

            focal_method = naive_result['focal_method']
            test_prefix = naive_result['test_prefix']
            statements = {
                'Alice': rag_result['history'][-1]['content'],
                'Bob': naive_result['history'][-1]['content'],
                'Charlie': fscot_result['history'][-1]['content'] + '\n' + fscot_result['history'][-3]['content']
            }
            history = {
                'RAGGenerator': rag_result['history'],
                'NaiveGenerator': naive_result['history'],
                'FourStepCoTGenerator': fscot_result['history']
            }
            data.append(pickle.loads(pickle.dumps(
                [id, focal_method, test_prefix,
                        naive_result['expected_value'], statements, history]
            )))
            pass
    print(f'Agreed: {agreed}, Disagreed: {len(data)}.')
    num_process = 10
    num_per_chunk = len(data) // num_process
    num_per_chunk += 1

    chunks = [data[i * num_per_chunk: (i + 1) * num_per_chunk]
              for i in range(num_process)]

    checklist = []
    with open(os.path.join(output_base,'differential_based_checklist-results.jsonl'),'r',encoding='utf-8') as reader:
        for line in reader.readlines():
            line = line.strip()
            if line != '': checklist.append(json.loads(line.strip()))
    checklist_chunks = [checklist[i * num_per_chunk: (i + 1) * num_per_chunk]
              for i in range(num_process)]

    assert len(chunks) == num_process
    if debug:
        # discussion(chunks[4], None, 0, output_base)
        discussion(chunks[4], checklist_chunks[4], 0, output_base)
        record_results(1)
        pass
    else:
        jobs = []
        for pid, chunk in enumerate(chunks):
            p = multiprocessing.Process(
                target=discussion, args=(chunk, checklist_chunks[pid], pid, output_base)
                # target=discussion, args=(chunk, None, pid, output_base)
            )
            jobs.append(p)
            p.start()

        for job in jobs:
            job.join()
        record_results(num_process)
    pass
