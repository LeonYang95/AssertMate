import sys
sys.path.extend(['.','..'])
import json
import os
import re
import subprocess
import tarfile
import shutil
import tree_sitter_java as ts_java
from tree_sitter import Parser, Language
from collections import Counter
from loguru import logger
from tqdm import tqdm

from utils.StaticAnalyzer import parseMethods
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../..')))
from AssertMate.data.defects4j import restore_prediction

defects4j_home = '/data/yanglin/data/defects4j'
d4j_proj_base = f'{defects4j_home}/d4j_projects'
code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

language = Language(ts_java.language())
parser = Parser(language)

# 加载对应项目的src和test的路径
with open(f"{code_base}/resources/test_src.json", "r") as f:
    bug_paths = json.load(f)


def extract_argument_from_response(response):
    argument = ''
    lines = response.split('\n')
    in_block = False
    for line in lines[1:]:
        if line.startswith('```'):
            if in_block:
                in_block = False
                continue
            else:
                in_block = True
                continue
        else:
            if not in_block:
                argument+= line+'\n'
                continue
            else:
                continue
    
    return argument

def normalize_junit_assertion(code):
    # 改进正则表达式，正确匹配字符串和字符字面量
    string_pattern = r'"(?:\\.|[^"\\])*"'  # 匹配双引号字符串
    string_pattern += r"|'(?:\\.|[^'\\])*'"  # 匹配单引号字符串

    # 使用re.split分割字符串和非字符串部分
    tokens = re.split(f'({string_pattern})', code)

    new_tokens = []
    for token in tokens:
        if re.fullmatch(string_pattern, token):
            new_tokens.append(token)
        else:
            normalized_token = re.sub(r'\s+', '', token)
            new_tokens.append(normalized_token)
    return ''.join(new_tokens)



def extract_assertion_from_response(llm_response: str, normalize=True) -> str:
    if llm_response == '':
        return ''
    lines = llm_response.split('\n')
    code_lines = []
    in_code_block = False
    for line in lines:
        if line.startswith('```'):
            if in_code_block:
                # 因为有续写模式的限制，只取第一个code block
                in_code_block = False
                break
            else:
                in_code_block = True
        elif in_code_block:
            code_lines.append(line)
        else:
            pass
    
    if in_code_block:
        # 防止模型复读导致没有生成完
        return ''
    
    if len(code_lines) == 1:
        if normalize: return normalize_junit_assertion(code_lines[0].strip())
        else: return code_lines[0].strip()
    code = '\n'.join(code_lines)

    # parse assertions
    cls_str = 'public class ABC { ' + code + ' }'
    assertions = []
    tree = parser.parse(bytes(cls_str, "utf-8"))
    if tree.root_node.has_error:
        cls_str = 'public class ABC { public void test() { ' + code + ' } }'
        tree = parser.parse(bytes(cls_str, "utf-8"))
        if tree.root_node.has_error:
            return ''
    query = language.query("(expression_statement) @exp")
    groups = query.captures(tree.root_node)
    for key, group in groups.items():
        child = group[0]
        if (child.children[0].type == 'method_invocation' and
                child.children[0].child_by_field_name('name').text.decode('utf-8').startswith('assert')):
            assertions.append(child.text.decode('utf-8'))
            pass
    if normalize: return normalize_junit_assertion(assertions[0]) if len(assertions)!=0 else ''
    else:
        return assertions[0] if len(assertions)!=0 else ''



def compress_subdirectories(base_dir):
    # 打压缩包
    # 确保base_dir存在
    if not os.path.exists(base_dir):
        print(f"目录 '{base_dir}' 不存在.")
        return

    # 遍历base_dir下的所有子目录
    for root, dirs, files in os.walk(base_dir):
        for dir_name in dirs:
            dir_path = os.path.join(root, f'{dir_name}/evosuite-tests')
            if not os.path.exists(dir_path):
                logger.warning('目录不存在: %s' % dir_path)
                continue
            arcname = os.listdir(dir_path)[0]
            dir_path = os.path.join(dir_path, arcname)
            output_filename = f"{code_base}/../../results/rq2_evosuite_baselines/evosuite-test-suites/{'-'.join(dir_name.split('_'))}f-evosuite.2.tar.bz2"

            logger.info(f"正在压缩: {dir_path} 到 {output_filename}...")

            # 使用tarfile压缩目录
            with tarfile.open(output_filename, "w:bz2") as tar:
                tar.add(dir_path, arcname=arcname)
                # tar.add(dir_path)

        # 只遍历一级子目录
        break


if __name__ == '__main__':
    responses = []
    inputs = []
    counter = Counter()
    with open(f"{code_base}/../../results/rq2_evosuite_baselines/evosuite_generation_normal_inputs.jsonl",'r',encoding='utf-8') as f:
        for line in f.readlines():
            inputs.append(json.loads(line.strip()))
    with open(f"{code_base}/../../results/repeated_runs/rq2_assertmate_run_0/verdict_final-multiple-results-individual-reranked.jsonl", 'r', encoding="utf-8") as f:
        for line in f.readlines():
            responses.append(restore_prediction(json.loads(line.strip()), 'defects4j_integration'))
    logger.info('loaded %d output results in total.'%len(responses))
    for one_response in tqdm(responses):
        id = one_response['id']

        if id >= len(inputs):
            logger.error(f"Found out of index error. Id in response is {id}, but the input file contains {len(inputs)} records. please check.")
            exit(-1)

        input = inputs[id]
        assert hash(input['focal_method']) == hash(one_response['focal_method'])


        bug_id = input['bug_id']
        counter[bug_id]+=1

        # 替换原始的测试类
        origin_test_class = input['test_class']['text']
        test_case_to_be_replaced = input['parent_test_case']
        generated_assertion = extract_assertion_from_response(one_response['response'], False)
        if not generated_assertion:
            logger.info(f"data id {id} has no assertion in the response.")
            continue
        

        # 替换测试用例
        origin_test_cases = parseMethods(origin_test_class, '@Test')
        for method in origin_test_cases:
            if method['method_text'] != test_case_to_be_replaced:
                origin_test_class = origin_test_class.replace(method['method_text'], '')

        if 'assert' in one_response['expected_value']:
            new_test_case = one_response['test_prefix'].replace('<AssertionPlaceHolder>', generated_assertion)
            # print(new_test_case)
            pass
        else:
            ut_lines = one_response['test_prefix'].split('\n')
            target_line = None
            for line in ut_lines:
                if '<expected_value>' in line:
                    target_line = line.strip()
                    break
            new_test_case = one_response['test_prefix'].replace(target_line,generated_assertion)
            # print(new_test_case)
        new_test_class = origin_test_class.replace(test_case_to_be_replaced, new_test_case)


        # 放入对应的目录
        new_test_case_file = input['test_file'].replace('evosuite_outputs','evosuite_integrated_outputs')
        output_dir = os.path.dirname(new_test_case_file)
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)
        with open(new_test_case_file, 'w',encoding='utf-8') as f:
            f.write(new_test_class)
        
        # 拷贝scaffolding.java文件
        source = input['test_file'].replace('.java','_scaffolding.java')
        if not os.path.exists(source):
            logger.error(f'Scaffolding file {source} does not exist.')
            continue
        with open(source,'r',encoding='utf-8') as r:
            scaffolding_content =   r.read()
        with open(source.replace('evosuite_outputs','evosuite_integrated_outputs'),'w',encoding='utf-8') as f:
            f.write(scaffolding_content)

        # 压缩
        dir_path = f'{code_base}/../../results/repeated_runs/rq2_assertmate_run_0/evosuite_integrated_outputs/{bug_id}/evosuite-tests'
        arcname = os.listdir(dir_path)[0]
        dir_path = os.path.join(dir_path, arcname)
        output_filename = f"{code_base}/../../results/rq2_evosuite_baselines/evosuite-test-suites/{'-'.join(bug_id.split('_'))}f-evosuite.{counter[bug_id]+1}.tar.bz2"

        logger.info(f"正在压缩: {dir_path} 到 {output_filename}...")

        # 使用tarfile压缩目录
        with tarfile.open(output_filename, "w:bz2") as tar:
            tar.add(dir_path, arcname=arcname)
                # tar.add(dir_path)

        pass

    pass
