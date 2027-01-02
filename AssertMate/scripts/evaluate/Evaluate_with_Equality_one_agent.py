import sys

sys.path.extend(['.', '..'])
import os, json
import re
from matplotlib_venn import venn3
import matplotlib.pyplot as plt

from loguru import logger
from utils.postprocessing import extract_assertion_from_response
from utils.file import load_jsonl_file_as_dict


code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../'))
output_base = os.path.join(code_base, 'results')


def summary_results(ids, results, ignore_empty_response=False):
    # global accuracy_results, correct_by_member, id, expected_value, member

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
        result = results[id]

        # make sure all the instances are in the same page.
        expected_value =re.sub(r'\s+','', result['expected_value'])

        if expected_value in ['assertTrue', 'assertFalse']:
            res[id]['type']= 'assertBoolean'
        elif expected_value in ['assertNull', 'assertNotNull']:
            res[id]['type'] = 'assertNullValues'
        else:
            res[id]['type']= 'assertEquals'


        # extract assertions
        response = extract_assertion_from_response(result['history'][-1]['content'])

        # check if the expected value is in the response
        if response == '':
            res[id]['empty_response'].append(m)

        m='member'
        if m not in res_by_member.keys():
            res_by_member['member'] = {'all': set(),
                                'assertEquals': set(),
                                'assertBoolean': set(),
                                'assertNullValues': set()}
        if expected_value in response:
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
    return res, res_by_member


if __name__ == '__main__':
    # Read output files.
    a = load_jsonl_file_as_dict(
        os.path.join(output_base, 'no_judge-first_round_speak_up-NaiveGenerator-results.jsonl'))

    # Collect all instance ids.
    all_instance_ids = list(a.keys())
    accuracy_results, correct_by_member = summary_results(all_instance_ids, a)
    
    # Summary
    total = len(all_instance_ids)
    all_corrected = sum([1 for id in all_instance_ids if len(accuracy_results[id]['members_corrected']) == 1])
    all_assertEquals = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertEquals'])
    all_assertBoolean = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertBoolean'])
    all_assertNullValues = sum([1 for id in accuracy_results.keys() if accuracy_results[id]['type'] == 'assertNullValues'])

    print(f'=== Accuracy: {all_corrected}/{total} = {all_corrected / total:.2%}. ===')
    for member, results in correct_by_member.items():
        ids = results['all']
        print(f"By Assertion Type: ")
        print(f"assertEquals {len(results['assertEquals'])}/{all_assertEquals}")
        print(f"assertBoolean {len(results['assertBoolean'])}/{all_assertBoolean}")
        print(f"assertNullValues {len(results['assertNullValues'])}/{all_assertNullValues}")
        print('== ')
    print(f'============================ ')
    pass