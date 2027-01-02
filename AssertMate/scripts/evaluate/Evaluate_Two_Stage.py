import sys

sys.path.extend(['.', '..'])
import os, json
from agents.Generator_Impls import *
from loguru import logger
from utils.file import load_jsonl_file
from collections import Counter
from utils.postprocessing import extract_assertion_from_response
from matplotlib_venn import venn3
import matplotlib.pyplot as plt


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
if __name__ == '__main__':
    final_correct = 0
    at_least_one_correct = 0
    unanimous_but_wrong = 0
    output_base = os.path.join(code_base,'results')

    naive_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-first_round_speak_up-NaiveGenerator-results.jsonl'))
    rag_results = load_jsonl_file(os.path.join(output_base, 'no_judge-first_round_speak_up-RAGGenerator-results.jsonl'))
    fscot_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-first_round_speak_up-FourStepCoTGenerator-results.jsonl'))
    assert len(naive_results) == len(rag_results) == len(fscot_results)
    total = len(naive_results)
    corrected= {}
    already_corrected = set()
    for i in range(len(naive_results)):
        assert naive_results[i]['id'] == rag_results[i]['id'] == fscot_results[i]['id']
        naive_result = naive_results[i]
        rag_result = rag_results[i]
        fscot_result = fscot_results[i]
        assert naive_result['id'] == rag_result['id'] == fscot_result['id']
        res_set = set()
        naive_response  =extract_assertion_from_response(naive_result['history'][-1]['content'])
        rag_response = extract_assertion_from_response(rag_result['history'][-1]['content'])
        fscot_response = extract_assertion_from_response(fscot_result['history'][-1]['content'])
        if naive_response != '':res_set.add(naive_response)
        if rag_response != '':res_set.add(rag_response)
        if fscot_response != '':res_set.add(fscot_response)
        if len(res_set) == 1:
            # They have reached a unanimous conclusion
            if any([
                naive_result['expected_value'] in x for x in res_set
            ]):
                final_correct +=1
                at_least_one_correct+=1
                correct_by_member['NaiveGenerator']+=1 if naive_response != '' else 0
                correct_by_member['RAGGenerator']+=1 if rag_response != '' else 0
                correct_by_member['FourStepCoTGenerator']+=1 if fscot_response != '' else 0

                if 'NaiveGenerator' not in corrected.keys():
                    corrected['NaiveGenerator'] = set()
                corrected['NaiveGenerator'].add(naive_result['id'])
                if 'RAGGenerator' not in corrected.keys():
                    corrected['RAGGenerator'] = set()
                corrected['RAGGenerator'].add(naive_result['id'])
                if 'FourStepCoTGenerator' not in corrected.keys():
                    corrected['FourStepCoTGenerator'] = set()
                corrected['FourStepCoTGenerator'].add(naive_result['id'])

                already_corrected.add(naive_result['id'])
                pass
            else:
                if res_set.pop() != '':
                    unanimous_but_wrong+=1
            pass
        else:
            if any([
                naive_result['expected_value'] in response for response in [
                    naive_response, rag_response, fscot_response
                ]
            ]):
                
                if naive_result['expected_value'] in naive_response:
                    correct_by_member['NaiveGenerator']+=1
                    if 'NaiveGenerator' not in corrected.keys():
                        corrected['NaiveGenerator'] = set()
                    corrected['NaiveGenerator'].add(naive_result['id'])
                    pass
                if naive_result['expected_value'] in rag_response:
                    correct_by_member['RAGGenerator']+=1
                    if 'RAGGenerator' not in corrected.keys():
                        corrected['RAGGenerator'] = set()
                    corrected['RAGGenerator'].add(naive_result['id'])
                    pass
                if naive_result['expected_value'] in fscot_response:
                    correct_by_member['FourStepCoTGenerator']+=1
                    if 'FourStepCoTGenerator' not in corrected.keys():
                        corrected['FourStepCoTGenerator'] = set()
                    corrected['FourStepCoTGenerator'].add(naive_result['id'])
                    pass

                at_least_one_correct +=1
                pass
            pass

    still_possible = 0
    correct_but_wrong = 0
    naive_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-debate-NaiveGenerator-results.jsonl'))
    rag_results = load_jsonl_file(os.path.join(output_base, 'no_judge-debate-RAGGenerator-results.jsonl'))
    fscot_results = load_jsonl_file(
        os.path.join(output_base, 'no_judge-debate-FourStepCoTGenerator-results.jsonl'))
    assert len(naive_results) == len(rag_results) == len(fscot_results)
    for i in range(len(naive_results)):
        assert naive_results[i]['id'] == rag_results[i]['id'] == fscot_results[i]['id']
        if naive_results[i]['id'] in already_corrected:
            continue
        naive_result = naive_results[i]
        rag_result = rag_results[i]
        fscot_result = fscot_results[i]
        assert naive_result['id'] == rag_result['id'] == fscot_result['id']
        res_set = set()
        naive_response  = extract_assertion_from_response(naive_result['history'][-1]['content'])
        rag_response = extract_assertion_from_response(rag_result['history'][-1]['content'])
        fscot_response = extract_assertion_from_response(fscot_result['history'][-1]['content'])
        if naive_response != '':res_set.add(naive_response)
        if rag_response != '':res_set.add(rag_response)
        if fscot_response != '':res_set.add(fscot_response)
        if len(res_set) == 1:
            # They have reached a unanimous conclusion
            if any([
                naive_result['expected_value'] in x for x in res_set
            ]) :
                final_correct += 1
                pass
            else:
                if any([inst['expected_value'] in extract_assertion_from_response(inst['history'][-1]['content']) for inst in [
                    naive_result,rag_result,fscot_result
                ]]):
                    correct_but_wrong +=1
                unanimous_but_wrong += 1
                print(naive_result['id'])
            pass
        else:
            if sum([
                1 if naive_result['expected_value'] in response else 0 for response in res_set
            ])>=2 :

                # if naive_result['expected_value'] in naive_result['history'][-1]['content']:
                #     correct_by_member['NaiveGenerator']+=1
                #     pass
                # if naive_result['expected_value'] in rag_result['history'][-1]['content']:
                #     correct_by_member['RAGGenerator']+=1
                #     pass
                # if naive_result['expected_value'] in fscot_result['history'][-1]['content']:
                #     correct_by_member['FourStepCoTGenerator']+=1
                #     pass
                #
                final_correct += 1
                pass
            elif any([
                 naive_result['expected_value'] in response for response in res_set
            ]):
                still_possible+=1
                # print(naive_result['id'])
            else:
                pass
            pass

    print(f'Final Correct: {final_correct}/{total} ({final_correct/total:.2%})')
    print(f'Still Possible: {still_possible}/{total} ({still_possible/total:.2%})')
    print(f'Unanimous But Wrong: {unanimous_but_wrong}/{total} ({unanimous_but_wrong/total:.2%})')
    print(f'Wrong after debate: {correct_but_wrong}/{total} ({correct_but_wrong/total:.2%})' )
    print(f'At Least One Correct: {at_least_one_correct}/{total} ({at_least_one_correct/total:.2%})')
    print(correct_by_member)
    plt.figure()
    venn = venn3(
        (
            corrected['NaiveGenerator'],
            corrected['RAGGenerator'],
            corrected['FourStepCoTGenerator']
        ),
        set_labels=('Naive','RAG','FSCoT')
    )
    plt.show()
    plt.savefig('figs/venn3.png')
    # print('Naive')
    # print('\n'.join(corrected['NaiveGenerator']))
    # print()
    # print('RAG')
    # print('\n'.join(corrected['RAGGenerator']))
    # print()
    # print('FourStepCoT')
    # print('\n'.join(corrected['FourStepCoTGenerator']))
    pass