import argparse
import json
import os
import pickle
import sys
from collections import Counter
from pathlib import Path

from tqdm import tqdm

sys.path.extend(['.', '..'])

from configuration import code_base, d4j_proj_base
from utils.UTRunner import Defects4jRunner
from utils.StaticAnalyzer import *
from utils.Preprocess import *
from utils.IOUtils import *

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True)
    parser.add_argument('--output-dir', type=Path, default=Path(code_base).parents[2] / 'runs/RQ2/llm_integration')
    args = parser.parse_args()
    from utils.CodeRetriever import bm25_similarity

    statistics = Counter()
    with open(os.path.join(code_base, 'resources/test_src.json'), 'rb') as reader:
        pathMapping = json.load(reader)

    runner = Defects4jRunner(d4j_proj_base)
   
    # 读取输入数据
    inputs = []
    recordedFocalMethod = set()
    with open(args.input, 'r', encoding='utf-8') as reader:
        for line in reader.readlines():
            inst = json.loads(line.strip())
            if inst['focal_method_signature'] in recordedFocalMethod:
                continue
            else:
                inputs.append(inst)
                recordedFocalMethod.add(inst['focal_method_signature'])

    assertGenInputs = []
    
    args.output_dir.mkdir(parents=True, exist_ok=True)
    writer = open(args.output_dir / 'llm_integration_inputs.jsonl', 'w', encoding='utf-8')
    fullRecorder = open(args.output_dir / 'llm_integration_failed_cases.jsonl','w', encoding='utf-8')
    detectedBugs = set()
    # 修改多进程入口
    for input in tqdm(inputs):
        # 找到 bugid 和对应的路径
        bugID = input['bug_id']

        if bugID in ['Mockito_11','Mockito_1','Mockito_22','Mockito_24']:
            continue
        
        # if bugID !='Closure_80':
        #     continue

        logger.info(bugID)

        testSourceDir = pathMapping[bugID]['test']
        generatedTestClass = extractTestClass(input['generated_test_class'])
        
        # 如果模型没有生成合法的测试类
        if not generatedTestClass:
            statistics['no valid code blocks']+=1
            continue
        
        importsToAdd = getImportsFromFocalClass(input['focal_class']['text'])
        className = parseClassName(generatedTestClass)
        classStr = importsToAdd + '\n' + generatedTestClass
        newTestFile = os.path.join(d4j_proj_base, f'{bugID}/fixed/{testSourceDir}/{className}.java')
        
        if os.path.exists(newTestFile):
            os.remove(newTestFile)
        continue
        # 写测试类
        writeTestClass(newTestFile, classStr)
        methods = parseMethods(classStr, requiredModifier='@Test')
        
        # 如果模型没有生成合法的测试类
        if not methods:
            statistics['no valid test cases']+=1
            continue
        


        statistics['total'] += len(methods)
        # 编译
        compileStatus, compileErrMsgs, compileErrLines = runner.runCompile(bugID, 'fixed')
        if not compileStatus:


            # 根据编译结果进行 refine
            newClassStr, correctedMethods, totalNumMethods = runner.refineTestClassByErrorLines(classStr, compileErrLines)
            # assert len(correctedMethods) + len(failed_uts) == totalNumMethods
            if not correctedMethods:
                statistics['total'] -= len(methods)
                continue

            # 再编译
            writeTestClass(newTestFile, newClassStr)
            compileStatus, compileErrMsgs, compileErrLines = runner.runCompile(bugID, 'fixed')
            if not compileStatus:
                # 如果还有问题，那么就去掉这条数据
                statistics['total'] -= len(methods)
                continue
            else:
                statistics['compiled'] += len(correctedMethods)
                # 提取出现编译错误的函数信息
                failed_uts = getFailedMethods(classStr, compileErrMsgs, compileErrLines)
                statistics['compilation_failed'] += len(failed_uts)
                # fullRecorder.write('\n'.join([json.dumps(m,ensure_ascii=False) for m in failed_uts])+'\n')
        else:
            failed_uts = []
            newClassStr = classStr
            correctedMethods = methods
            statistics['compiled'] += len(correctedMethods)

        
        # 运行测试，收集测试结果
        execStatus, execErrMsgs, failingTests = runner.runTest(bugID, 'fixed')
        if execStatus:
            statistics['passed'] += len(correctedMethods)
            classStrForBugDetect = newClassStr
        else:
            statistics['passed'] += len(correctedMethods) - len(failingTests)
            classStrForBugDetect = runner.removeFailedUTFromClassStr(newClassStr, failingTests)
            for failingTest, errMsg in zip(failingTests, execErrMsgs):

                # 去掉非assertion error的case
                if 'AssertionFailedError' not in errMsg:
                    continue


                # 有测试失败的测试用例，记录为测试断言生成任务的输入
                newInput = pickle.loads(pickle.dumps(input))
                newInput['test_case_signature'] = failingTest
                testCaseName = failingTest.split('::')[1]
                newInput['test_case'] = \
                    [m['method_text'] for m in correctedMethods if m['method_name'] == testCaseName][0]

                # 检索相似的测试用例用作 RAG 的输入
                retrieveSource = [m['method_text'] for m in correctedMethods if m['method_name'] != testCaseName]
                retrievedTestCase = ''
                sim = -1
                for oneSource in retrieveSource:
                    curSim = bm25_similarity(newInput['test_case'], oneSource)
                    if curSim > sim:
                        sim = curSim
                        retrievedTestCase = oneSource
                newInput['retrieved_test_case'] = retrievedTestCase
                newInput['parent_test_case'] = newInput['test_case']
                newInput['test_file'] = newTestFile
                newInput['test_class']['text'] = newClassStr
                newInput['failing_error'] = errMsg
                newInput.pop('generated_test_class')
                writer.write(json.dumps(newInput, ensure_ascii=False) + '\n')
        
        # bug 检测能力
        buggyTestFile = newTestFile.replace('fixed','buggy')
        writeTestClass(buggyTestFile,classStrForBugDetect)
        buggyExecStatus, buggyExecErrMsgs, buggyFailingTests = runner.runTest(bugID, 'buggy')
        if not buggyExecStatus:
            if "Test Crashed" in buggyExecErrMsgs:
                pass
            else:
                if any(className == classSig.split('::')[0] and 'Assertion' in exceptionMsg for exceptionMsg, classSig in zip(buggyExecErrMsgs,buggyFailingTests)):
                    detectedBugs.add(bugID)
        
        # 记录仅测试断言包含编译问题的case
        for method in failed_uts:
            newInput = pickle.loads(pickle.dumps(input))
            newInput['test_case_signature'] = parseClassName(newClassStr)+'::'+method['method_name']
            testCaseName = method['method_name']
            newInput['test_case'] = method['method_text']
            retrieveSource = [m['method_text'] for m in correctedMethods]
            retrievedTestCase = ''
            sim = -1
            for oneSource in retrieveSource:
                try:
                    curSim = bm25_similarity(newInput['test_case'], oneSource)
                except:
                    continue
                if curSim > sim:
                    sim = curSim
                    retrievedTestCase = oneSource
            newInput['retrieved_test_case'] = retrievedTestCase
            newInput['parent_test_case'] = newInput['test_case']
            newInput['test_file'] = newTestFile
            newInput['test_class']['text'] = newClassStr
            newInput['failing_error'] = method['compile_error_messages']
            newInput['failling_lines'] = method['compile_error_lines']
            newInput.pop('generated_test_class')
            fullRecorder.write(json.dumps(newInput, ensure_ascii=False) + '\n')


    writer.close()
    fullRecorder.close()
    print(statistics)
    print(detectedBugs)
    print(len(detectedBugs))
    pass
