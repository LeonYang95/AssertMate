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
output_base = os.path.join(code_base, '../RQ1/results/group_19')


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

    byAssertType = Counter()
    for id in all_instance_ids:
        assert a[id]['expected_value'] == b[id]['expected_value'] == c[id]['expected_value']
        expected_value = re.sub(r'\s+', '', a[id]['expected_value'])
        naive_response = extract_assertion_from_response(a[id]['history'][-1]['content'])
        rag_response = extract_assertion_from_response(b[id]['history'][-1]['content'])
        fscot_response = extract_assertion_from_response(c[id]['history'][-1]['content'])
        response_list = [naive_response, rag_response, fscot_response]
        num_corrected = 0
        for response in response_list:
            if expected_value in response:
                num_corrected += 1
        if num_corrected == 1:
            if expected_value in ['assertTrue', 'assertFalse', 'assertNull', 'assertNotNull']:
                byAssertType[expected_value] += 1
            else:
                byAssertType['assertEquals'] +=1
        
    print(byAssertType)

    
    pass
