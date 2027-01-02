import sys

sys.path.extend(['.', '..'])
import os, json
import re
import pickle
from matplotlib_venn import venn3
import matplotlib.pyplot as plt
import hashlib

from loguru import logger
from utils.postprocessing import extract_assertion_from_response
from utils.file import load_jsonl_file_as_dict


code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
output_base = os.path.join(code_base, '../RQ1/results/logprobs_defects4j_v100')


if __name__ == '__main__':
    # Read output files.
    
    # a = os.path.join(output_base, 'first_round_speak_up-NaiveGenerator-results.jsonl')
    # b = os.path.join(output_base, 'first_round_speak_up-RAGGenerator-results.jsonl')
    # c = os.path.join(output_base, 'first_round_speak_up-FourStepCoTGenerator-results.jsonl')

    # a = os.path.join(output_base, 'first_round_multiple_responses-NaiveGenerator-results.jsonl')
    # b = os.path.join(output_base, 'first_round_multiple_responses-RAGGenerator-results.jsonl')
    # c = os.path.join(output_base, 'first_round_multiple_responses-FourStepCoTGenerator-results.jsonl')
    
    # for file in [a,b,c]:
    # # for file in [a]:
    #     new_writer = open(file+'.out','w',encoding='utf-8')
    #     with open(file,'r',encoding='utf-8') as reader:
    #         for line in reader.readlines():
    #             instance = json.loads(line.strip())
    #             responses = [(resp, prob) for (resp, prob) in sorted(zip(instance['responses'], instance['probs']), key = lambda x:x[1], reverse=True)]
    #             instance.pop('responses')
    #             instance.pop('test_case')
    #             instance.pop('test_prefix')
    #             instance.pop('duration')
    #             instance.pop('retrieved_test_case')
    #             instance.pop('retrieved_focal_method')
    #             instance['focal_method'] = hashlib.md5(instance['focal_method'].encode('utf-8')).hexdigest()
    #             instance.pop('probs')
    #             instance['response'] = responses[0][0]
    #             instance['prob'] =responses[0][1]
    #             history = instance.pop('history')
    #             # instance['response'] = history[-1].get('content')
    #             new_writer.write(json.dumps(instance, ensure_ascii=False) +'\n')
    #     new_writer.close()

    a = os.path.join(output_base,'verdict_without_confidence_final-multiple-results-individual-reranked.jsonl')
    new_writer = open(a+'.out','w',encoding='utf-8')
    with open(a,'r',encoding='utf-8') as reader:
        for line in reader.readlines():
            instance = json.loads(line.strip())
            instance['focal_method'] = hashlib.md5(instance['focal_method'].encode('utf-8')).hexdigest()
            instance.pop('confidences')
            # instance.pop('test_case')
            instance.pop('test_prefix')

            # Judge Verdict
            instance.pop('history')
            instance.pop('statements')

            # Debate
            # if 'NaiveGenerator' in instance:instance.pop('NaiveGenerator')
            # if 'RAGGenerator' in instance: instance.pop('RAGGenerator')
            # if 'FourStepCoTGenerator' in instance: instance.pop('FourStepCoTGenerator')
            # instance['response'] = f"```java\n{instance['unanimous_conclusion']}\n```"


            new_writer.write(json.dumps(instance, ensure_ascii=False) +'\n')
    new_writer.close()

