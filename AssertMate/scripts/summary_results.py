import os
import json
from loguru import logger
from collections import Counter
import sys

sys.path.extend(['.', '..'])
from agents.Generator_Impls import *
from utils.file import load_jsonl_file
from utils.postprocessing import extract_assertion_from_response




def load_jsonl_file_as_dict(file_path) -> dict:
    if not os.path.exists(file_path):
        logger.error(f'Target JSONL file {file_path} does not exist.')
        return {}
    else:
        res = {}
        with open(file_path, 'r', encoding='utf-8') as reader:
            for line in reader.readlines():
                line = line.strip()
                if line == '':
                    continue
                else:
                    d = json.loads(line)
                    res[d['id']] = d['record']
        return res


def load_first_round_jsonl_file_as_dict(file_path) -> dict:
    if not os.path.exists(file_path):
        logger.error(f'Target JSONL file {file_path} does not exist.')
        return {}
    else:
        res = {}
        with open(file_path, 'r', encoding='utf-8') as reader:
            for line in reader.readlines():
                line = line.strip()
                if line == '':
                    continue
                else:
                    d = json.loads(line)
                    res[d['id']] = pickle.loads(pickle.dumps(d))
        return res


code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../'))
members = [
    'NaiveGenerator',
    'RAGGenerator',
    'FourStepCoTGenerator'
]
correct_by_member = Counter()


def summary_by_assert_type():
    final_correct = 0
    total_count_by_assert_type = Counter()
    correct_by_assert_type = {
        'NaiveGenerator': Counter(),
        'RAGGenerator': Counter(),
        'FSCoTGenerator': Counter()
    }
    output_base = os.path.join(
        code_base, 'results')

    naive_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-first_round_speak_up-NaiveGenerator-results.jsonl'))
    rag_results = load_jsonl_file(os.path.join(
        output_base, 'no_judge-first_round_speak_up-RAGGenerator-results.jsonl'))
    fscot_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-first_round_speak_up-FourStepCoTGenerator-results.jsonl'))
    assert len(naive_results) == len(rag_results) == len(fscot_results)

    for i in range(len(naive_results)):
        assert naive_results[i]['id'] == rag_results[i]['id'] == fscot_results[i]['id']

        naive_result = naive_results[i]
        rag_result = rag_results[i]
        fscot_result = fscot_results[i]

        expected_value = naive_result['expected_value']
        if expected_value in ['assertTrue', 'assertFalse']:
        # if expected_value in ['true','false'] and 'assertEquals' not in naive_result['test_case']:
            total_count_by_assert_type['boolean'] += 1
        else:
            total_count_by_assert_type['equals'] += 1

        res_set = set()
        naive_response = extract_assertion_from_response(
            naive_result['history'][-1]['content'])
        rag_response = extract_assertion_from_response(
            rag_result['history'][-1]['content'])
        fscot_response = extract_assertion_from_response(
            fscot_result['history'][-1]['content'])
        res_set.add(naive_response)
        res_set.add(rag_response)
        res_set.add(fscot_response)
        if len(res_set) == 1:
            # They have reached a unanimous conclusion
            if any([
                naive_result['expected_value'] in x for x in res_set
            ]):
                final_correct += 1
                if expected_value in ['assertTrue', 'assertFalse']:
                # if expected_value in ['true','false'] and 'assertEquals' not in naive_result['test_case']:
                    correct_by_assert_type['NaiveGenerator']['boolean'] += 1
                    correct_by_assert_type['RAGGenerator']['boolean'] += 1
                    correct_by_assert_type['FSCoTGenerator']['boolean'] += 1
                else:
                    correct_by_assert_type['NaiveGenerator']['equals'] += 1
                    correct_by_assert_type['RAGGenerator']['equals'] += 1
                    correct_by_assert_type['FSCoTGenerator']['equals'] += 1
                pass

            pass
        else:
            if any([
                naive_result['expected_value'] in response for response in [
                    naive_response, rag_response, fscot_response
                ]
            ]):
                if naive_result['expected_value'] in naive_response:
                    if expected_value in ['assertTrue', 'assertFalse']:
                    # if expected_value in ['true','false'] and 'assertEquals' not in naive_result['test_case']:
                        correct_by_assert_type['NaiveGenerator']['boolean'] += 1
                    else:
                        correct_by_assert_type['NaiveGenerator']['equals'] += 1
                    pass
                if naive_result['expected_value'] in rag_response:
                    if expected_value in ['assertTrue', 'assertFalse']:
                    # if expected_value in ['true','false'] and 'assertEquals' not in naive_result['test_case']:
                        correct_by_assert_type['RAGGenerator']['boolean'] += 1
                    else:
                        correct_by_assert_type['RAGGenerator']['equals'] += 1
                    pass
                if naive_result['expected_value'] in fscot_response:
                    if expected_value in ['assertTrue', 'assertFalse']:
                    # if expected_value in ['true','false'] and 'assertEquals' not in naive_result['test_case']:
                        correct_by_assert_type['FSCoTGenerator']['boolean'] += 1
                    else:
                        correct_by_assert_type['FSCoTGenerator']['equals'] += 1
                    pass
                pass
            pass
    print(correct_by_assert_type)
    print(total_count_by_assert_type)
    pass

def summary_by_num_tokens_in_expected_value_for_assertEquals():
    from javalang import tokenizer

    output_base = os.path.join(
        code_base, 'results/dc7b-test_retri-by_test_case-Jaccard-input-extend-boolean_fixed')
    naive_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-first_round_speak_up-NaiveGenerator-results.jsonl'))
    rag_results = load_jsonl_file(os.path.join(
        output_base, 'no_judge-first_round_speak_up-RAGGenerator-results.jsonl'))
    fscot_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-first_round_speak_up-FourStepCoTGenerator-results.jsonl'))
    assert len(naive_results) == len(rag_results) == len(fscot_results)

    length_counter = Counter()

    for i in range(len(naive_results)):
        assert naive_results[i]['id'] == rag_results[i]['id'] == fscot_results[i]['id']

        naive_result = naive_results[i]
        rag_result = rag_results[i]
        fscot_result = fscot_results[i]

        expected_value = naive_result['expected_value']
        if expected_value in ['assertTrue', 'assertFalse']:
            continue
        res_set = set()
        naive_response = extract_assertion_from_response(
            naive_result['history'][-1]['content'])
        rag_response = extract_assertion_from_response(
            rag_result['history'][-1]['content'])
        fscot_response = extract_assertion_from_response(
            fscot_result['history'][-1]['content'])
        res_set.add(naive_response)
        res_set.add(rag_response)
        res_set.add(fscot_response)
        if len(res_set) == 1:
            # They have reached a unanimous conclusion
            if any([
                naive_result['expected_value'] in x for x in res_set
            ]):
                pass
            else:
                try:
                    tokens = [
                        tok.value for tok in tokenizer.tokenize(expected_value)]
                    length_counter[len(tokens)] += 1
                except Exception as e:
                    # length_counter[1] += 1
                    pass
            pass
        else:
            if any([
                naive_result['expected_value'] in x for x in res_set
            ]):
                pass
            else:
                try:
                    tokens = [
                        tok.value for tok in tokenizer.tokenize(expected_value)]
                    length_counter[len(tokens)] += 1
                except Exception as e:
                    # length_counter[1] += 1
                    pass
            pass
    import matplotlib.pyplot as plt
    max_length = max(length_counter.keys())
    lengths = list(range(max_length + 1))

    counts = [length_counter.get(length, 0) for length in lengths]

    plt.bar(lengths, counts)
    plt.xlabel('Length')
    plt.ylabel('Occurrence')
    plt.show()
    plt.savefig('figs/wrong_length_distribution.png')
    for length, count in length_counter.most_common(5):
        print(length, count)

def summary_by_whether_expected_value_is_in_test_prefix():

    output_base = os.path.join(
        code_base, 'results')

    naive_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-first_round_speak_up-NaiveGenerator-results.jsonl'))
    rag_results = load_jsonl_file(os.path.join(
        output_base, 'no_judge-first_round_speak_up-RAGGenerator-results.jsonl'))
    fscot_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-first_round_speak_up-FourStepCoTGenerator-results.jsonl'))
    assert len(naive_results) == len(rag_results) == len(fscot_results)

    in_prefix = Counter()
    outside_prefix = Counter()

    for i in range(len(naive_results)):
        assert naive_results[i]['id'] == rag_results[i]['id'] == fscot_results[i]['id']

        naive_result = naive_results[i]
        rag_result = rag_results[i]
        fscot_result = fscot_results[i]
        
        expected_value = naive_result['expected_value']
        if expected_value in ['assertTrue', 'assertFalse']:
            continue
        res_set = set()
        naive_response = extract_assertion_from_response(
            naive_result['history'][-1]['content'])
        rag_response = extract_assertion_from_response(
            rag_result['history'][-1]['content'])
        fscot_response = extract_assertion_from_response(
            fscot_result['history'][-1]['content'])
        res_set.add(naive_response)
        res_set.add(rag_response)
        res_set.add(fscot_response)
        if len(res_set) == 1:
            # They have reached a unanimous conclusion
            if any([
                naive_result['expected_value'] in x for x in res_set
            ]):
                pass
            else:
                if expected_value in naive_result['test_prefix']:
                    in_prefix['Naive']+=1
                    in_prefix['RAG']+=1
                    in_prefix['FSCoT']+=1
                else:
                    outside_prefix['Naive']+=1
                    outside_prefix['RAG']+=1
                    outside_prefix['FSCoT']+=1
            pass
        else:
            if expected_value in naive_result['test_prefix']:
                if expected_value not in naive_response:
                    in_prefix['Naive']+=1
                if expected_value not in rag_response:
                    in_prefix['RAG']+=1
                if expected_value not in fscot_response:
                    in_prefix['FSCoT']+=1
                pass
            else:
                if expected_value not in naive_response:
                    outside_prefix['Naive']+=1
                if expected_value not in rag_response:
                    outside_prefix['RAG']+=1
                if expected_value not in fscot_response:
                    outside_prefix['FSCoT']+=1
                pass
            pass
    print(in_prefix, outside_prefix)
if __name__ == '__main__':
    # summary_by_assert_type()
    # summary_by_num_tokens_in_expected_value_for_assertEquals()
    summary_by_whether_expected_value_is_in_test_prefix()
    # ids = set()
    # with open('results/dc7b-test_retri-by_test_case-Jaccard-input-extend/no_judge-first_round_speak_up-RAGGenerator-results.jsonl','r',encoding='utf-8') as reader:
    #     for line in reader.readlines():
    #         line = line.strip()
    #         if line == '': continue
    #         inst = json.loads(line)
            
    #         if id not in ids:
    #             ids.add(inst['id'])
    #             print(inst['id'])
    #         else:
    #             print(inst['id'])
        
    # pass
