import os
import json
from json import JSONDecodeError
from loguru import logger 

code_base = os.path.abspath(os.path.join(os.path.dirname(__file__),'..'))


def extract_test_class_from_response(response_text):
    lines = response_text.split('\n')
    in_block = False
    code_lines = []
    for line in lines:
        if line.strip().startswith('```') and not in_block:
            in_block = True
            continue
        elif line.strip().endswith('```') and in_block:
            break
        elif in_block:
            code_lines.append(line)
            pass
        else:
            pass
        pass
    return '\n'.join(code_lines)

def read_inputs(in_file):
    instances = []
    with open(in_file,'r',encoding='utf-8') as reader:
        idx = 0
        for line in reader.readlines():
            try:
                instances.append(json.loads(line.strip()))
            except JSONDecodeError:
                logger.warning(f'Line {idx+1} encountered JsonDecodeError, skipped.')
            finally:
                idx+=1
    logger.info(f'Loaded {len(instances)} instances in total.')
    return instances


if __name__ == "__main__":
    instances = read_inputs(f'{code_base}/../../results/rq2_evosuite_baselines/integration_llm_base_uts_v2.jsonl')
    for one_instance in instances:
        generated_test_class = extract_test_class_from_response(one_instance['generated_test_class'])
        break
    pass
