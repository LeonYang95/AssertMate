import sys

sys.path.extend(['.', '..', sys.path[0] + '/../../../AssertMate'])
import os, json
import re
from matplotlib_venn import venn3
import matplotlib.pyplot as plt

from loguru import logger
from utils.postprocessing import extract_assertion_from_response
from utils.file import load_jsonl_file_as_dict


code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))
output_base = os.path.join(code_base, 'results/group_19')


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
        naive_response = extract_assertion_from_response(naive_result['history'][-1]['content'])
        rag_response = extract_assertion_from_response(rag_result['history'][-1]['content'])
        fscot_response = extract_assertion_from_response(fscot_result['history'][-1]['content'])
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

def summary_debate_results(debated_records):
    results = {}
    res_by_member = {

    }

    for id, res in debated_records.items():
        if id not in results.keys():
            results[id] = {
                "members_corrected": [],
                'type':'',
                'empty_response' :[]
            }
        
        expected_value =re.sub(r'\s+','', res['expected_value'])
        if expected_value in ['assertTrue', 'assertFalse']:
            results[id]['type']= 'assertBoolean'
        elif expected_value in ['assertNull', 'assertNotNull']:
            results[id]['type'] = 'assertNullValues'
        else:
            results[id]['type']= 'assertEquals'
        

        if res['unanimous_conclusion']:
            # 如果各个agent之间达成了一致
            if expected_value in res['unanimous_conclusion']:
                results[id]['members_corrected'] = ['Naive','RAG','FSCoT']
            pass
        else:
            # specify output instances for each strategy
            naive_response = ''
            rag_result = ''
            fscot_result = ''
            

            # extract assertions
            if 'NaiveGenerator' in res:
                naive_result = res["NaiveGenerator"]
                naive_response = extract_assertion_from_response(naive_result[-1]['content'])
                pass
            if 'RAGGenerator' in res:
                rag_result = res["RAGGenerator"]
                rag_response = extract_assertion_from_response(rag_result[-1]['content'])
                pass
            if 'FourStepCoTGenerator' in res:
                fscot_result = res["FourStepCoTGenerator"]
                fscot_response = extract_assertion_from_response(fscot_result[-1]['content'])
                pass
            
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
                    results[id]['empty_response'].append(m)

                if m not in res_by_member.keys():
                    res_by_member[m] = {'all': set(),
                                        'assertEquals': set(),
                                        'assertBoolean': set(),
                                        'assertNullValues': set()}

                if expected_value in response:
                    if has_assertThat: print(m+ ' corrected')
                    results[id]['members_corrected'].append(m)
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
                        results[id]['members_corrected'].append(m)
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
    return results, res_by_member


if __name__ == '__main__':
    # Read output files.
    a = load_jsonl_file_as_dict(
        os.path.join(output_base, 'no_judge-first_round_speak_up-NaiveGenerator-results.jsonl'))

    b = load_jsonl_file_as_dict(
        os.path.join(output_base, 'no_judge-first_round_speak_up-RAGGenerator-results.jsonl'))

    c = load_jsonl_file_as_dict(
        os.path.join(output_base, 'no_judge-first_round_speak_up-FourStepCoTGenerator-results.jsonl'))

    # Make sure the number of instances are the same.
    assert len(a) == len(b) == len(c)

    # Collect all instance ids.
    all_instance_ids = list(a.keys())
    accuracy_results, correct_by_member = summary_results(all_instance_ids, {'naive': a, 'rag': b, 'fscot': c})
    


    # Summary
    total = len(all_instance_ids)
    corrected_ids = set([id for id in all_instance_ids if len(accuracy_results[id]['members_corrected']) == 3])
    all_corrected = len(corrected_ids)
    majority_corrected_ids = [id for id in all_instance_ids if len(accuracy_results[id]['members_corrected']) >=2]
    by_majority_voting = len(majority_corrected_ids)
    upper_bound_ids = [id for id in all_instance_ids if len(accuracy_results[id]['members_corrected']) !=0]
    upper_bound = len(upper_bound_ids)
    all_assertEquals = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertEquals'])
    all_assertBoolean = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertBoolean'])
    all_assertNullValues = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertNullValues'])
    
    print(f"==== Before Debating ====")
    print(f"Accuracy: {all_corrected} / {total} = {all_corrected/total:.2%}")
    print(f"Accuracy by Majority Voting: {by_majority_voting} / {total} = {by_majority_voting/total:.2%}")
    print(f"Accuracy Upperbound: {upper_bound} / {total} = {upper_bound/total:.2%}")
    print(f'Accuracy by Members:')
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

    # Debated Part
    debated_records = load_jsonl_file_as_dict(
        os.path.join(output_base,'debate_final-results.jsonl'))
    debated_instance_ids = list(debated_records.keys())
    debated_results, corrected_by_member_after_debate = summary_debate_results(debated_records)

    
    debated_corrected_ids = set().union(corrected_ids)
    debated_majority_ids = set().union(majority_corrected_ids)
    debated_upper_bound_ids = set().union(upper_bound_ids)
    for id, res in debated_results.items():
        if len(res['members_corrected']) == 3:
            debated_corrected_ids.add(id)
        elif len(res['members_corrected'] )>=2:
            debated_majority_ids.add(id)
        elif len(res['members_corrected'] )>= 1:
            debated_upper_bound_ids.add(id)
        pass




    all_corrected = len(debated_corrected_ids)
    by_majority_voting = len(debated_majority_ids)
    upper_bound = len(debated_upper_bound_ids)

    print(f"==== After Debating ====")
    print(f"Accuracy: {all_corrected} / {total} = {all_corrected/total:.2%}")
    print(f"Majority Voting: {by_majority_voting} / {total} = {by_majority_voting/total:.2%}")
    print(f"Upper Bound: {upper_bound} / {total} = {upper_bound/total:.2%}")

    exit(0)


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
    with open(os.path.join(output_base,'failing_cases-by_verdict-no_assertEquals_exclusion.jsonl'),'w',encoding='utf-8') as writer:
        from collections import Counter
        byAssertTypes = Counter()
        for id in debated_instance_ids:
            if len(verdict_res[id]['members_corrected']) == 0 and len(accuracy_results[id]['members_corrected']) >=2:
                expected_value  = final_verdicts[id]['expected_value']
                # fscot_response = extract_assertion_from_response(final_verdicts[id]['history'][-1]['content'])
                record_inst = {
                    'id':final_verdicts[id]['id'],
                    'verdict':final_verdicts[id]['response'],
                    'expected_value':final_verdicts[id]['expected_value'],
                    'NaiveGenerator':a[id],
                    'RAGGenerator':b[id],
                    'FSCoTGenerator':c[id],
                }
                writer.write(json.dumps(record_inst,ensure_ascii=False)+'\n')
                pass
        print(byAssertTypes)
    pass
