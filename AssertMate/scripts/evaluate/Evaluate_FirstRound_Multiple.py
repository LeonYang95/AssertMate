import sys

sys.path.extend(['.', '..'])
import os, json
import re
from matplotlib_venn import venn3
import matplotlib.pyplot as plt
from collections import Counter

from loguru import logger
from utils.postprocessing import extract_assertion_from_response
from utils.file import load_jsonl_file_as_dict


code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))
output_base = os.path.join(code_base, '../RQ1/results/group_21_logprobs_reranking')
boolean_expected_values = ['assertTrue','assertFalse']
nullable_expected_values = ['assertNull','assertNotNull']

def top_k_evaluation(response_dict):
    found_ids = []
    correct_ranking = [-1]*len(response_dict)
    correct_ranking_by_assertion_type = {
        'assertTrue':Counter(),
        'assertFalse':Counter(),
        'assertNull':Counter(),
        'assertNotNull':Counter(),
        'assertEquals':Counter()
    }
    for id,(record_id, record) in enumerate(response_dict.items()):
        expected_value =re.sub(r'\s+','', record['expected_value'])
        generated_assertions = [extract_assertion_from_response(response)[7:] for response in record['responses']]
        for i, assertion in enumerate(generated_assertions):
            if expected_value in boolean_expected_values or expected_value in nullable_expected_values:
                if assertion.startswith(expected_value):
                    correct_ranking[id] = i
                    correct_ranking_by_assertion_type[expected_value][i] +=1
                    break
                else:
                    continue
            else:
                if expected_value in assertion:
                    correct_ranking[id] = i
                    correct_ranking_by_assertion_type['assertEquals'][i]+=1
                    break
                else:
                    continue
        if correct_ranking[id]!=-1:
            found_ids.append(record_id)

    print('==== Top K Evaluation Result ====')
    top1_count = len([i for i in correct_ranking if i == 0])
    top3_count = len([i for i in correct_ranking if i < 3 and i >= 0])
    top5_count = len([i for i in correct_ranking if i < 5 and i >= 0])
    top10_count = len([i for i in correct_ranking if i < 10 and i >= 0])
    total = len(correct_ranking)
    print(f'Top1 {top1_count} / {total}  = {top1_count/total:.2%}')
    print(f'Top3 {top3_count} / {total} = {top3_count/total:.2%} ')
    print(f'Top5 {top5_count} / {total} = {top5_count/total:.2%}')
    print(f'Top10 {top10_count} / {total} = {top10_count/total:.2%}')
    print('==== Top K Evaluation Result ====')
    return found_ids

def reranked_top_k_evaluation(ids, a,b,c):
    correct_ranking = [-1]*len(ids)
    for id, instance_id in enumerate(ids):
        all_responses_with_probs = {}
        a_record = a[instance_id]
        b_record = b[instance_id]
        c_record = c[instance_id]
        a_responses = a_record['responses']
        b_responses = b_record['responses']
        c_responses = c_record['responses']
        a_probs = a_record['probs']
        b_probs = b_record['probs']
        c_probs = c_record['probs']
        
        # deduplicate
        for response, prob in zip(a_responses+b_responses+c_responses, a_probs+b_probs+c_probs):
            assertion = extract_assertion_from_response(response, normalize=True)
            if assertion not in all_responses_with_probs:
                all_responses_with_probs[assertion] = (response, prob)
            else:
                if prob > all_responses_with_probs[assertion][1]:
                    all_responses_with_probs[assertion] = (response, prob)
        all_responses_with_probs = [v for _, v in all_responses_with_probs.items()]
        all_responses_with_probs = sorted(all_responses_with_probs, key=lambda x: x[1], reverse=True)
        expected_value = re.sub(r'\s+','', a_record['expected_value'])
        all_responses = [r[0] for r in all_responses_with_probs] 
        generated_assertions = [extract_assertion_from_response(response)[7:] for response in all_responses]
        for i, assertion in enumerate(generated_assertions):
            if expected_value in boolean_expected_values or expected_value in nullable_expected_values:
                if assertion.startswith(expected_value):
                    correct_ranking[id] = i
                    break
                else:
                    continue
            else:
                if expected_value in assertion:
                    correct_ranking[id] = i
                    break
                else:
                    continue
    print('==== Reranked Top K Evaluation Result ====')
    top1_count = len([i for i in correct_ranking if i == 0])
    top3_count = len([i for i in correct_ranking if i < 3 and i >= 0])
    top5_count = len([i for i in correct_ranking if i < 5 and i >= 0])
    top10_count = len([i for i in correct_ranking if i < 10 and i >=0])
    total = len(correct_ranking)
    print(f'Top1 {top1_count} / {total}  = {top1_count/total:.2%}')
    print(f'Top3 {top3_count} / {total} = {top3_count/total:.2%} ')
    print(f'Top5 {top5_count} / {total} = {top5_count/total:.2%}')
    print(f'Top10 {top10_count} / {total} = {top10_count/total:.2%}')
    print('==== Reranked Top K Evaluation Result ====')
    pass

if __name__ == '__main__':
    # Read output files.
    a = load_jsonl_file_as_dict(
        os.path.join(output_base, 'first_round_multiple_responses-NaiveGenerator-results.jsonl'))

    b = load_jsonl_file_as_dict(
        os.path.join(output_base, 'first_round_multiple_responses-RAGGenerator-results.jsonl'))

    c = load_jsonl_file_as_dict(
        os.path.join(output_base, 'first_round_multiple_responses-FourStepCoTGenerator-results.jsonl'))

    # Make sure the number of instances are the same.
    assert len(a) == len(b) == len(c)

    # Collect all instance ids.
    all_instance_ids = list(a.keys())
    print('Naive Generator:')
    found_ids = top_k_evaluation(a)
    print('RAG Generator:')
    found_ids.extend(top_k_evaluation(b))
    print('FSCoT Generator:')
    found_ids.extend(top_k_evaluation(c))
    print('Reranked:')
    reranked_top_k_evaluation(all_instance_ids,a,b,c)
    unique_found_ids = list(set(found_ids))
    print(f'Upper bound: {len(unique_found_ids)} / {len(a)} = {len(unique_found_ids)/len(a):.2%}')
    pass