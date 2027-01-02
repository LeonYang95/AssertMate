from multiprocessing import Pool
from entities.CodeEntities import Method, Class
from utils.UTGenerator import Generator_for_UTGen
from tqdm import *
from loguru import logger
import json
import os
import sys

sys.path.extend(['.', '..'])


code_base = os.path.abspath(os.path.dirname(__file__))


def inference(input):
    i, sub_data = input
    output_writer = open(os.path.join(
        code_base, f'../../../datasets/human_written_prefixes/evaluation/integration_llm_base_uts_v2.jsonl_{i}'), 'w', encoding='utf-8')
    for group in tqdm(sub_data):
        response = generator.generate(
            method_instance=group[0],
            class_instance=group[1],
            other_methods=group[2]
        )
        jsondict = group[3]
        jsondict['generated_test_class'] = response
        output_writer.write(json.dumps(jsondict, ensure_ascii=False) + '\n')
    output_writer.close()


if __name__ == '__main__':
    generator = Generator_for_UTGen()
    data = []
    with open(os.path.join(code_base, '../../../datasets/human_written_prefixes/evaluation/defects4j_inputs_with_candidates.jsonl'), 'rb') as reader:
        for line in reader.readlines():
            input_obj = json.loads(line.strip())
            fm_obj = Method(
                name="",
                modifier="",
                text=input_obj['focal_method'],
                return_type="",
                params=[],
                class_sig="",
                docstring="",
            )
            fm_obj._signature = input_obj['focal_method_signature']
            fc_obj = Class(
                package_name="",
                modifier='',
                name=input_obj['focal_class']['name'],
                text=input_obj['focal_class']['text'],
                imports=input_obj['focal_class']['imports'],
                superclass=input_obj['focal_class']['superclass'],
                interface=input_obj['focal_class']['interface'],
            )
            fc_obj._fields = input_obj['focal_class']['fields_dict']
            other_methods = input_obj['focal_class']['other_methods']
            data.append((fm_obj, fc_obj, other_methods, input_obj))

    num_process = 5
    num_per_chunk = len(data) // num_process + 1
    print(num_per_chunk)
    chunks = [
        (i, data[i*num_per_chunk:(i+1)*num_per_chunk])
        for i in range(num_process)
    ]

    with Pool(processes=num_process) as pool:
        pool.map(inference, chunks)

    output_writer = open(os.path.join(
        code_base, f'../../../datasets/human_written_prefixes/evaluation/integration_llm_base_uts_v2.jsonl'), 'w', encoding='utf-8')
    for i in range(num_process):
        with open(os.path.join(code_base, f'../../../datasets/human_written_prefixes/evaluation/integration_llm_base_uts_v2.jsonl_{i}'), 'r', encoding='utf-8') as f:
            output_writer.write(f.read().strip())
        pass
    output_writer.close()

    logger.info('All Done')
    pass
