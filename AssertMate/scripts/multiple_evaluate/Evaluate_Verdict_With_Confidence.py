import sys

sys.path.extend(['.', '..'])
import os, json
import re
from matplotlib_venn import venn3
import matplotlib.pyplot as plt

from loguru import logger
from utils.postprocessing import extract_assertion_from_response
from utils.file import load_jsonl_file_as_dict


code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))
# output_base = os.path.join(code_base, 'results/logprobs_integration_defects4j')

output_base = os.path.join(code_base, '../RQ1/results/logprobs_defects4j_v100')

def summary_results(ids, response_dict, ignore_empty_response=False):
    # global accuracy_results, correct_by_member, id, expected_value, member
    naive_results = response_dict['naive']
    rag_results = response_dict['rag']
    fscot_results = response_dict['fscot']
    res = {}
    res_by_member = {

    }

    for id in ids:
        if id not in res.keys():
            res[id] = {
                "members_corrected": [],
                'type':'',
                'empty_response' :[]
            }
        # specify output instances for each strategy
        naive_result = naive_results[id]
        rag_result = rag_results[id]
        fscot_result = fscot_results[id]

        # make sure all the instances are in the same page.
        assert naive_result['expected_value'] == rag_result['expected_value'] == fscot_result['expected_value']
        expected_value =re.sub(r'\s+','', naive_result['expected_value'])

        if expected_value in ['assertTrue', 'assertFalse']:
            res[id]['type']= 'assertBoolean'
        elif expected_value in ['assertNull', 'assertNotNull']:
            res[id]['type'] = 'assertNullValues'
        else:
            res[id]['type']= 'assertEquals'


        # extract assertions
        naive_response = extract_assertion_from_response(naive_result['responses'][0])
        rag_response = extract_assertion_from_response(rag_result['responses'][0])
        fscot_response = extract_assertion_from_response(fscot_result['responses'][0])
        has_assertThat = False
        if any([
            'assertThat' in response for response in [naive_response, rag_response, fscot_response]
        ]):
            has_assertThat = True
            print('naive:'+naive_response)
            print('rag:' + rag_response)
            print('fscot:'+ fscot_response)

        # check if the expected value is in the response
        for m, response in zip(['Naive', 'RAG', 'FSCoT'], [naive_response, rag_response, fscot_response]):
            if response == '':
                res[id]['empty_response'].append(m)

            if m not in res_by_member.keys():
                res_by_member[m] = {'all': set(),
                                    'assertEquals': set(),
                                    'assertBoolean': set(),
                                    'assertNullValues': set()}

            if expected_value in response:
                if has_assertThat: print(m+ ' corrected')
                res[id]['members_corrected'].append(m)
                res_by_member[m]['all'].add(id)
                if expected_value in ['assertTrue', 'assertFalse']:
                    res_by_member[m]['assertBoolean'].add(id)
                elif expected_value in ['assertNull', 'assertNotNull']:
                    res_by_member[m]['assertNullValues'].add(id)
                else:
                    res_by_member[m]['assertEquals'].add(id)

            else:
                if (expected_value == 'true' and 'assertTrue' in response) or (
                        expected_value == 'false' and 'assertFalse' in response):
                    res[id]['members_corrected'].append(m)
                    res_by_member[m]['all'].add(id)
                    if expected_value in ['assertTrue', 'assertFalse']:
                        res_by_member[m]['assertBoolean'].add(id)
                    elif expected_value in ['assertNull', 'assertNotNull']:
                        res_by_member[m]['assertNullValues'].add(id)
                    else:
                        res_by_member[m]['assertEquals'].add(id)
                        pass
                    pass
                pass
            pass
        pass
    return res, res_by_member

def summary_verdict_results(ids, verdict_results, ignore_empty_response=False):
    # global accuracy_results, correct_by_member, id, expected_value, member
    res = {}
    res_by_member = {
    }

    for id in ids:
        if id not in res.keys():
            res[id] = {
                "members_corrected": [],
                'type':'',
                'empty_response' :[],
                'expected_value':''
            }
        # specify output instances for each strategy
        result = verdict_results[id]

        # make sure all the instances are in the same page.
        # res[id]['expected_value']=result['expeted_value']
        expected_value =re.sub(r'\s+','', result['expected_value'])
        if expected_value in ['assertTrue', 'assertFalse']:
            res[id]['type']= 'assertBoolean'
        elif expected_value in ['assertNull', 'assertNotNull']:
            res[id]['type'] = 'assertNullValues'
        else:
            res[id]['type']= 'assertEquals'


        # extract assertions
        response = extract_assertion_from_response(result['response'])
        if  'assertThat' in response  :
            print('verdict:'+ response)

        # check if the expected value is in the response
        if response == '':
            res[id]['empty_response'].append('verdict')

        if 'verdict' not in res_by_member.keys():
            res_by_member['verdict'] = {'all': set(),
                                'assertEquals': set(),
                                'assertBoolean': set(),
                                'assertNullValues': set()}

        if expected_value in response:
            res[id]['members_corrected'].append('verdict')
            res_by_member['verdict']['all'].add(id)
            if expected_value in ['assertTrue', 'assertFalse']:
                res_by_member['verdict']['assertBoolean'].add(id)
            elif expected_value in ['assertNull', 'assertNotNull']:
                res_by_member['verdict']['assertNullValues'].add(id)
            else:
                res_by_member['verdict']['assertEquals'].add(id)

        else:
            if (expected_value == 'true' and 'assertTrue' in response) or (
                    expected_value == 'false' and 'assertFalse' in response):
                res[id]['members_corrected'].append('verdict')
                res_by_member['verdict']['all'].add(id)
                if expected_value in ['assertTrue', 'assertFalse']:
                    res_by_member['verdict']['assertBoolean'].add(id)
                elif expected_value in ['assertNull', 'assertNotNull']:
                    res_by_member['verdict']['assertNullValues'].add(id)
                else:
                    res_by_member['verdict']['assertEquals'].add(id)
                    pass
                pass
            pass
        pass
    return res, res_by_member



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
    accuracy_results, correct_by_member = summary_results(all_instance_ids, {'naive': a, 'rag': b, 'fscot': c})
    
    # Verdict part.
    final_verdicts = load_jsonl_file_as_dict(
        os.path.join(output_base,'verdict_final-multiple-results-overall-reranked.jsonl'))
    for id, res in final_verdicts.items():
        res['expected_value'] = a[id]['expected_value']
    debated_instance_ids = list(final_verdicts.keys())
    verdict_res, _ = summary_verdict_results(debated_instance_ids,final_verdicts)


    # Summary
    total = len(all_instance_ids)
    corrected_ids = set([id for id in all_instance_ids if len(accuracy_results[id]['members_corrected']) == 3])
    all_corrected = len(corrected_ids)
    majority_corrected_ids = [id for id in all_instance_ids if len(accuracy_results[id]['members_corrected']) >=2 ]
    by_majority_voting = len(majority_corrected_ids)
    all_assertEquals = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertEquals'])
    all_assertBoolean = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertBoolean'])
    all_assertNullValues = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertNullValues'])

    # 将Majority Voting中正确了的assertTrue/False, assertNull/NotNull类型的断言认为是正确的
    # 主要原因是在judge verdict中忽略了这类数据，因此会导致实际计入的accuracy的分子变少
    for id in majority_corrected_ids:
        if id in corrected_ids:
            # 如果是三个人达成一致，且正确的case，那么直接跳过
            continue
        if a[id]['expected_value'] in ['assertTrue','assertFalse','assertNull','assertNotNull']:
            # 否则如果是限定的四种assertion，且majority voting之后已经能够正确生成，+1
            corrected_ids.add(id)
            all_corrected +=1

    compared_to_majority_voting = set()
    added =0
    skipped = 0
    for id in debated_instance_ids:
        if id in corrected_ids:
            skipped +=1
            continue
        add = False
        if len(verdict_res[id]['members_corrected']) == 1:
            corrected_ids.add(id)
            add = True
        else:
            if id in majority_corrected_ids:
                compared_to_majority_voting.add(id)
        if add:
            all_corrected += 1
            added+=1

    print("debated %d"%len(debated_instance_ids))
    print('skipped %d'%skipped)
    print('added %d'%added)
    print("compared %d" %len(compared_to_majority_voting))
    # all_corrected += sum([1 for id in debated_instance_ids if len(debated_accuracy_results[id]['members_corrected']) >=2])
    # all_assertEquals += sum([1 for id in debated_accuracy_results.keys() if debated_accuracy_results[id]['type'] == 'assertEquals'])
    # all_assertBoolean += sum([1 for id in debated_accuracy_results.keys() if debated_accuracy_results[id]['type'] == 'assertBoolean'])
    # all_assertNullValues += sum([1 for id in debated_accuracy_results.keys() if debated_accuracy_results[id]['type'] == 'assertNullValues'])

    print(f'=== Overall accuracy: {all_corrected}/{total} = {all_corrected / total:.2%}. ===')
    upper_bound = sum([1 for id in all_instance_ids if len(accuracy_results[id]['members_corrected']) != 0])
    print(f'=== By majority voting: {by_majority_voting}/{total} = {by_majority_voting / total:.2%}. ===')
    print(f'=== Upper bound: {upper_bound}/{total} = {upper_bound / total:.2%}. ===')
    print(f'=== Accuracy by Members (Upper Bound): === ')
    unique_by_members = {
        'Naive': len(
            correct_by_member['Naive']['all'].difference(correct_by_member['RAG']['all']).difference(correct_by_member['FSCoT']['all'])),
        'RAG': len(
            correct_by_member['RAG']['all'].difference(correct_by_member['Naive']['all']).difference(correct_by_member['FSCoT']['all'])),
        'FSCoT': len(
            correct_by_member['FSCoT']['all'].difference(correct_by_member['Naive']['all']).difference(correct_by_member['RAG']['all'])),
    }
    for member, results in correct_by_member.items():
        ids = results['all']
        print(f'== {member}: {len(ids)}/{total} = {len(ids) / total:.2%}, unique: {unique_by_members[member]}')
        print(f"By Assertion Type: ")
        print(f"assertEquals {len(results['assertEquals'])}/{all_assertEquals}")
        print(f"assertBoolean {len(results['assertBoolean'])}/{all_assertBoolean}")
        print(f"assertNullValues {len(results['assertNullValues'])}/{all_assertNullValues}")
        print('== ')
    print(f'============================ ')


    print(f'=== Accuracy by Members (Final): === ')
    for member, results in correct_by_member.items():
        ids = results['all']
        print(f"By Assertion Type: ")
        print(f"assertEquals {len(results['assertEquals'])}/{all_assertEquals}")
        print(f"assertBoolean {len(results['assertBoolean'])}/{all_assertBoolean}")
        print(f"assertNullValues {len(results['assertNullValues'])}/{all_assertNullValues}")
        print('== ')
    print(f'============================ ')


    # Drawing pictures for difference analysis.
    # plt.figure()
    # venn = venn3((
    #     correct_by_member['Naive']['all'],
    #     correct_by_member['RAG']['all'],
    #     correct_by_member['FSCoT']['all'],
    # ), set_labels=('Naive', 'RAG', 'FSCoT'))
    # plt.show()
    # with open(os.path.join(output_base,'failing_cases-by_verdict-no_assertEquals_exclusion.jsonl'),'w',encoding='utf-8') as writer:
    #     from collections import Counter
    #     byAssertTypes = Counter()
    #     for id in debated_instance_ids:
    #         if len(verdict_res[id]['members_corrected']) == 0 and len(accuracy_results[id]['members_corrected']) >=2:
    #             expected_value  = final_verdicts[id]['expected_value']
    #             # fscot_response = extract_assertion_from_response(final_verdicts[id]['responses'][0])
    #             record_inst = {
    #                 'id':final_verdicts[id]['id'],
    #                 'verdict':final_verdicts[id]['response'],
    #                 'expected_value':final_verdicts[id]['expected_value'],
    #                 'NaiveGenerator':a[id],
    #                 'RAGGenerator':b[id],
    #                 'FSCoTGenerator':c[id],
    #             }
    #             writer.write(json.dumps(record_inst,ensure_ascii=False)+'\n')
    #             pass
    #     print(byAssertTypes)
    # pass
