import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

from loguru import logger

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from utils.checkouts import PROJECTS, UT_ROOT, comparisons
sys.path.insert(0, str(UT_ROOT.parents[2]))
from AssertMate.data.defects4j import restore_prediction
from utils.JavaAnalyzer import extract_assertion_from_response, replace_assertion, find_params_in_assertion

boolean_expected_value = ['assertTrue', 'assertFalse']
nullable_expected_value = ['assertNull', 'assertNotNull']
valid_bug_ids = "Closure_144,Closure_80,Closure_142,Closure_169,Closure_66,Closure_56,Compress_15,Compress_40,Compress_16,Compress_6,Compress_11,Compress_47,Compress_42,Compress_13,Codec_4,Chart_20,Chart_12,Chart_11,Chart_16,Chart_8,Chart_15,Cli_32,Cli_19,Cli_18,Cli_17,Math_69,Math_37,Math_99,Math_5,Math_96,Math_11,Math_72,Math_94,Math_6,Math_27,Math_30,Math_57,Math_47,Math_63,Math_74,Math_46,Math_92,Math_15,Time_26,Time_15,Time_17,Time_12,Time_14,Lang_3,Lang_34,Lang_4,Lang_36,Lang_40,Lang_15,Lang_53,Lang_29,Lang_14,Lang_7,Lang_30,Lang_24,Lang_11,Jsoup_58,Jsoup_11,Jsoup_45,Jsoup_73,Jsoup_67,Jsoup_48,Jsoup_65,Jsoup_77,Jsoup_31,Jsoup_3,Jsoup_16,Jsoup_18,Jsoup_4,Jsoup_28,Jsoup_52,Jsoup_76,Jsoup_64,Jsoup_33,Jsoup_20,Jsoup_1,Jsoup_42,Jsoup_15,Jsoup_24,Jsoup_25,Jsoup_61,Jsoup_44,Jsoup_17,Jsoup_69,Jsoup_93,Jsoup_14,Jsoup_38,Jsoup_39,Jsoup_83,Jsoup_35,Jsoup_21,Jsoup_82,Jsoup_9,Jsoup_30,Jsoup_27,Jsoup_2,Jsoup_51,Jsoup_75,Csv_3,Csv_14,Csv_15,Mockito_30,Mockito_26,Mockito_11,Mockito_24,Collections_26,Collections_27".split(
    ',')
d4j_project_base = PROJECTS
comparison_group = comparisons()


def _build_test_case(instance, comparison_instance, generated_assertion):
    expected_value = restore_prediction(instance)['expected_value']
    test_prefix = instance['test_prefix'] if 'test_prefix' in instance else comparison_instance['test_prefix']
    if '<Assertion_PlaceHolder>' in test_prefix:
        return test_prefix.replace('<Assertion_PlaceHolder>', generated_assertion)
    if expected_value in boolean_expected_value or expected_value in nullable_expected_value:
        return test_prefix.replace('<AssertionPlaceHolder>', generated_assertion)
    return replace_assertion(test_prefix, generated_assertion)


def bug_detect(instances):
    global comparison_group, valid_bug_ids
    failed_ids = []
    failed_reasons = Counter()
    for instance in instances:
        comparison_instance = comparison_group[instance['id']]
        assert hashlib.md5(comparison_instance['focal_method'].encode('utf-8')).hexdigest() == hashlib.md5(
            instance['focal_method'].encode('utf-8')).hexdigest()
        # assert hashlib.md5(comparison_instance['focal_method'].encode('utf-8')).hexdigest() == instance['focal_method']
        bug_id = comparison_instance['bug_id']
        if bug_id not in valid_bug_ids:
            failed_reasons['not_valid_bugs'] +=1
            continue
        if bug_id in ['Mockito_18', 'Mockito_1']:
            continue
        test_case_file = comparison_instance['buggy_test_file']
        # 替换掉原本的测试断言
        model_response = None
        if 'response' in instance :
            model_response = instance['response'] 
        elif 'history' in instance and 'responses' not in instance:
            model_response = instance['history'][-1]['content']
        elif 'unanimous_conclusion' in instance:
            model_response = f"```java\n{instance['unanimous_conclusion']}\n```\n"
        elif 'responses' in instance:
            max_prob = 0
            final_response = ''
            for one_response, prob in zip(instance['responses'], instance['probs']):
                if prob > max_prob:
                    max_prob = prob
                    final_response  = one_response
            model_response = final_response

        else:
            logger.error('Unknown key for output')
            logger.info(instance)
            raise ValueError("Unsupported assertion prediction")

        # For deepseek r1
        # model_response = instance['history'][1]['content']
        # response_lines = model_response.split('\n')
        # for idx,line in enumerate(response_lines):
        #     if line.strip().startswith("</think>"):
        #         model_response = '\n'.join(response_lines[idx:])
        #         break
        
        generated_assertion = extract_assertion_from_response(model_response)


        if generated_assertion == '':
            continue
        new_test_case = _build_test_case(instance, comparison_instance, generated_assertion)
        if not new_test_case:
            continue
        new_test_class = comparison_instance['test_class']['text'].replace(comparison_instance['parent_test_case'],
                                                                           new_test_case)
        original_test_class = Path(test_case_file).read_bytes()
        try:
            logger.info(f'bug id :{bug_id}')

            with open(test_case_file, 'w', encoding='utf-8') as writer:
                writer.write(new_test_class)

            cwd = d4j_project_base / bug_id / 'buggy'
            failing_tests = cwd / 'failing_tests'
            failing_tests.unlink(missing_ok=True)
            ret = subprocess.run(['defects4j', 'test'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
            res_output = ret.stdout.decode('utf-8')
            if res_output == 'Failing tests: 0\n':
                pass
            else:
                logger.info('Failed')
                recorded = False
                if failing_tests.exists():
                    with open(failing_tests, 'r', encoding='utf-8') as reader:
                        for line in reader.readlines():
                            if not line.startswith(' '):
                                if 'Assertion' in line:
                                    failed_ids.append(instance['id'])
                                    failed_reasons['assertion_error'] += 1
                                    recorded = True
                                    break
                        if not recorded:
                            failed_reasons['other'] += 1
                else:
                    failed_reasons['no_failing_test_file'] += 1

        finally:
            # No matter what, write back the original class.
            # write_test_class(bug_id, 'fixed', comparison_instance['test_class']['text'])
            Path(test_case_file).write_bytes(original_test_class)

    logger.info(f'==== Failed Bug ids ====')
    logger.info(f'{failed_ids}')
    logger.info('==== Top5 Failed Reasons====')
    for reason, count in failed_reasons.most_common(5):
        print(reason, count)
    return list(failed_ids)


def cal_pass_rate(instances):
    global comparison_group
    corrected_ids = set()
    passed_ids = set()
    executed_ids = set()
    compiled_ids = set()
    failed_compile_ids = set()
    passed = 0
    total = 0
    compiled = 0
    verified = 0
    corrected = 0
    for instance in instances:
        total += 1
        comparison_instance = comparison_group[instance['id']]
        assert hashlib.md5(comparison_instance['focal_method'].encode('utf-8')).hexdigest() == hashlib.md5(
            instance['focal_method'].encode('utf-8')).hexdigest()

        # for v_100 data only
        # assert hashlib.md5(comparison_instance['focal_method'].encode('utf-8')).hexdigest() == instance['focal_method']


        bug_id = comparison_instance['bug_id']

        if bug_id in ['Mockito_18', 'Mockito_1','Mockito_22','Math_100','Mockito_24']:
            total -= 1
            continue

        test_case_file = comparison_instance['test_file']
        expected_value = restore_prediction(instance)['expected_value']

        # 替换掉原本的测试断言
        model_response = None
        if 'response' in instance :
            model_response = instance['response']

        elif 'history' in instance and 'responses' not in instance:
            model_response = instance['history'][-1]['content']
        elif 'unanimous_conclusion' in instance:
            model_response = f"```java\n{instance['unanimous_conclusion']}\n```\n"
        elif 'responses' in instance:
            max_prob = 0
            final_response = ''
            for one_response, prob in zip(instance['responses'], instance['probs']):
                if prob > max_prob:
                    max_prob = prob
                    final_response  = one_response
            model_response = final_response

        else:
            logger.error('Unknown key for output')
            logger.info(instance)
            raise ValueError("Unsupported assertion prediction")

        # For deepseek r1
        # model_response = instance['history'][1]['content']
        # response_lines = model_response.split('\n')
        # for idx,line in enumerate(response_lines):
        #     if line.strip().startswith("</think>"):
        #         model_response = '\n'.join(response_lines[idx:])
        #         break


        if model_response.startswith('<think>'):
            lines = model_response.split('\n')
            finished = False
            for idx,line in enumerate(lines):
                if line.strip().endswith('</think>'):
                    model_response = '\n'.join(lines[idx+1:])
                    finished = True
                    break
            if not finished:
                model_response = ''


        generated_assertion = extract_assertion_from_response(model_response)

        if generated_assertion == '':
            continue
        is_correct = False
        if expected_value in generated_assertion:
            corrected += 1
            is_correct = True
            corrected_ids.add(instance['id'])
        new_test_case = _build_test_case(instance, comparison_instance, generated_assertion)
        if not new_test_case:
            continue
        new_test_class = comparison_instance['test_class']['text'].replace(comparison_instance['parent_test_case'],
                                                                           new_test_case)
        original_fixed = Path(test_case_file).read_bytes()
        try:
            # write_test_class(bug_id, 'fixed', new_test_class)
            logger.info(f'bug id :{bug_id}')
            with open(test_case_file, 'w', encoding='utf-8') as writer:
                writer.write(new_test_class)
            cwd = d4j_project_base / bug_id / 'fixed'
            ret = subprocess.run(['defects4j', 'test'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
            res_output = ret.stdout.decode('utf-8')
            if res_output == 'Failing tests: 0\n':
                compiled +=1
                compiled_ids.add(instance['id'])
                passed += 1
                executed_ids.add(instance['id'])
                passed_ids.add(instance['id'])
                logger.info('Passed')
                if not is_correct and expected_value not in boolean_expected_value and expected_value not in nullable_expected_value:
                    logger.debug(expected_value + ' vs. ' + generated_assertion)
            else:
                logger.info('Failed')
                if ret.returncode == 0:
                    compiled += 1
                    compiled_ids.add(instance['id'])
                else:
                    failed_compile_ids.add(instance['id'])
                if is_correct:
                    if expected_value in boolean_expected_value or expected_value in nullable_expected_value:
                        if generated_assertion.startswith(expected_value):
                            logger.debug(
                                f'{bug_id}: assertion match validated for generated boolean/null assertion.')
                            verified += 1
                            passed_ids.add(instance['id'])
                    else:
                        if '<expected_value>' in generated_assertion:
                            logger.debug(
                                f'{bug_id}: placeholder detected in generated assertion, skipping validation.')
                        else:
                            params = find_params_in_assertion(generated_assertion)
                            if expected_value in params:
                                logger.debug(
                                    f'{bug_id}: assertion value validation passed.')
                                verified += 1
                                passed_ids.add(instance['id'])
                            else:
                                corrected -= 1
                                corrected_ids.remove(instance['id'])
                                logger.debug(bug_id)
                                logger.debug(
                                    f"expected value {expected_value}, generated assertion {generated_assertion}.")
                else:
                    pass
        finally:
            # No matter what, write back the original class.
            # write_test_class(bug_id, 'fixed', comparison_instance['test_class']['text'])
            Path(test_case_file).write_bytes(original_fixed)
    if not total:
        raise ValueError('No eligible instances to evaluate')
    ret = {}
    ret['accuracy'] = corrected / total
    ret['compile_rate'] = compiled / total
    ret['executed-ids'] = sorted(executed_ids)
    ret['evaluated'] = total
    ret['pass-rate'] = passed / total
    ret['fixed-pass-rate'] = (verified + passed) / total
    ret['corrected-ids'] = list(corrected_ids)
    ret['passed-ids'] = list(passed_ids)
    ret['compiled-ids'] = list(compiled_ids)
    ret['failed-compile-ids'] = list(failed_compile_ids)
    logger.info(f'Accuracy: {corrected} / {total} = {corrected / total:.2%}')
    logger.info(f'Pass Rate: {passed} / {total} = {passed / total:.2%}')
    logger.info(
        f'Fixed-pass: {passed + verified} / {total}  = {(verified + passed) / total :.2%}')
    logger.info(f'Corrected IDs: {corrected_ids}')
    logger.info(f'Passed IDs: {passed_ids}')
    return ret
    pass




if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description="Run Defects4J on generated assertion JSONL files")
    parser.add_argument("--input_base", type=Path, required=True)
    parser.add_argument("--output_base", type=Path)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--files", nargs="+",
                        default=["verdict_final-multiple-results-with-confidence-individual-reranked.jsonl"])
    args = parser.parse_args()
    source = args.input_base.resolve()
    output = (args.output_base or source).resolve()
    output.mkdir(parents=True, exist_ok=True)
    for file_name in args.files:
        if Path(file_name).name != file_name or not file_name.endswith(".jsonl"):
            parser.error("--files accepts JSONL filenames within --input_base")
        with (source / file_name).open(encoding="utf-8") as reader:
            data = [json.loads(line) for line in reader if line.strip()]
        data = data[:args.limit or None]
        if not data or len({item["id"] for item in data}) != len(data):
            raise ValueError(f"Expected nonempty input with unique IDs: {file_name}")
        record = cal_pass_rate(data)
        failed_instance_ids = set(bug_detect(data))

        def detected(passed):
            return sorted({comparison_group[i]["bug_id"] for i in failed_instance_ids.intersection(passed)})

        result = {
            "group": file_name,
            "evaluated": record["evaluated"],
            "accuracy": record["accuracy"],
            "compile_rate": record["compile_rate"],
            "pass_rate": record["fixed-pass-rate"],
            "detected_bugs": detected(record["passed-ids"]),
            "executed_pass_rate": record["pass-rate"],
            "executed_passed_ids": record["executed-ids"],
            "executed_detected_bugs": detected(record["executed-ids"]),
            "corrected_ids": sorted(record["corrected-ids"]),
            "passed_ids": sorted(record["passed-ids"]),
            "compiled_ids": sorted(record["compiled-ids"]),
            "failed_compile_ids": sorted(record["failed-compile-ids"]),
            "buggy_failed_ids": sorted(failed_instance_ids),
        }
        path = output / (Path(file_name).stem + "-res.json")
        with path.open("x", encoding="utf-8") as writer:
            writer.write(json.dumps(result, ensure_ascii=False) + "\n")
        logger.info(f"Results saved to {path}")