import sys

sys.path.extend(['.', '..'])
from tqdm import tqdm
from loguru import logger
from dotmap import DotMap
from collections import Counter
import pickle
import random
import multiprocessing
import re
import yaml
import json
import os


from agents.base.llm import DeepSeek
from utils.file import load_jsonl_file_as_dict
from utils.postprocessing import extract_assertion_from_response, extract_argument_from_response
from agents.Judge import Judge
from agents.Generator_Impls import NaiveGenerator, RAGGenerator, FourStepCoTGenerator



random.seed(888)

code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../'))
with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
    config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))
# judge_model = DeepSeek33B(config)
debate_model = DeepSeek(config)
judge_model = DeepSeek(config)

# 做character名字映射
generator2role = {
    'RAGGenerator': 'Alice',
    'NaiveGenerator': 'Bob',
    'FourStepCoTGenerator': 'Charlie'
}
role2generator = dict([(v, k) for k, v in generator2role.items()])

# if debugging mode.
debug = True
output_base = os.path.join(code_base, '../RQ1/results/group_19')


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


def cross_validate_refine(data, pid, output_base):
    output_file = os.path.join(output_base,'cross_validation_final-{}-results.jsonl'.format(pid))
    members = [
        NaiveGenerator(debate_model),
        RAGGenerator(debate_model),
        FourStepCoTGenerator(debate_model)
    ]
    judge = Judge(judge_model)
    if debug:
        data = data[:10]
    record_instances = []
    for one_instance in tqdm(data, desc='PID {} Refining'.format(pid)):
        id, focal_method, test_prefix, expected_value, statements, history = one_instance
        
        # 提取Argument和proposed assertion
        initial_responses = {}
        for generator in generator2role.keys():
            initial_responses[generator] = {
                'proposed_assertion': extract_assertion_from_response(history[generator][-1]['content'], False),
                'argument': extract_argument_from_response(history[generator][-1]['content']),
                'normalized_assertion': extract_assertion_from_response(history[generator][-1]['content'],True)
            }

        # 记录数据
        record_instance = {}
        record_instance['id'] = id
        record_instance['expected_value'] = expected_value
        record_instance['focal_method'] = focal_method
        record_instance['test_prefix'] = test_prefix

        if expected_value in ['assertTrue','assertFalse','assertNull','assertNotNull']:
            response_prefix = 'the assertion should be:\n```java\nassert'
            pass
        else:
            response_prefix = 'the assertion should be:\n```java\nassertEquals('
            pass

        for member in members:
            member_name = member.__class__.__name__
            selected_responses = pickle.loads(pickle.dumps(initial_responses))
            selected_responses.pop(member_name)
            member_opinion = statements[generator2role[member_name]]

            # 记录历史
            member.update_history(history[member_name])

            if debug: 
                logger.debug(f"I am {generator2role[member_name]} and my opinion is {member_opinion}")

            if debug: logger.debug('Revising.')
            revised_responses = member.cross_validation_revise(
                other_responses= selected_responses,
                prefix = response_prefix
            )
            all_responses = revised_responses + [history[member_name][-1]['content']]
            refined_opinions = [extract_assertion_from_response(response, True) for response in revised_responses] + [initial_responses[member_name]['normalized_assertion']]
            tmp = set(refined_opinions)
            if len(tmp) == 1:
                record_instance[member_name] = {
                    'assertion':initial_responses[member_name]['normalized_assertion'],
                    'history' : history[member_name]
                }
                continue
            else:
                responses_for_judge = []
                added = set()
                for response, assertion in zip(all_responses,refined_opinions):
                    if assertion not in added:
                        added.add(assertion)
                        responses_for_judge.append(response)

                difference = judge.analyze_difference(
                    responses = responses_for_judge
                )
                new_member = NaiveGenerator(debate_model)
                new_member.update_history(history['NaiveGenerator'])
                # difference = kwargs['difference']
                # previous_answers = kwargs['previous_answers']
                # prefix = kwargs['prefix']
                revised_response = new_member.guided_refine(
                    difference = difference,
                    previous_answers = responses_for_judge,
                    prefix = 'I think '+response_prefix
                )
                record_instance[member_name] = {
                    'assertion':extract_assertion_from_response(revised_response, False),
                    'history' : pickle.loads(pickle.dumps(new_member.history))
                }


        # 记录数据
        record_instances.append(pickle.loads(pickle.dumps(record_instance)))

    with open(output_file,'w',encoding='utf-8') as writer:
        for record in record_instances:
            writer.write(json.dumps(record, ensure_ascii=False) + '\n')
    if debug: logger.debug('Process {} done.'.format(pid))
    

def record_results(num_process: int):
    final_file = os.path.join(
        output_base, 'cross_validation_final-results.jsonl')
    formatter = os.path.join(output_base,
                             'cross_validation_final-{}-results.jsonl')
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
            expected_value = naive_result['expected_value']
            focal_method = naive_result['focal_method']
            test_prefix = naive_result['test_prefix']
            statements = {
                'Alice': extract_assertion_from_response(rag_result['history'][-1]['content'], normalize=False),
                'Bob': extract_assertion_from_response(naive_result['history'][-1]['content'], normalize=False),
                'Charlie': extract_assertion_from_response(fscot_result['history'][-1]['content'], normalize=False),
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

    assert len(chunks) == num_process
    if debug:
        cross_validate_refine(chunks[4], 0, output_base)
        record_results(1)
        pass
    else:
        jobs = []
        for pid, chunk in enumerate(chunks):
            p = multiprocessing.Process(
                target=cross_validate_refine, args=(chunk, pid, output_base)
            )
            jobs.append(p)
            p.start()
        for job in jobs:
            job.join()
        record_results(num_process)
    pass
