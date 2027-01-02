import json
import os
import pickle
import sys
import tarfile
from collections import Counter

from tqdm import tqdm

sys.path.extend(['.', '..'])
from json import JSONDecodeError
from configuration import code_base, d4j_proj_base
from utils.UTRunner import Defects4jRunner
from utils.StaticAnalyzer import *
from utils.Preprocess import *
from utils.IOUtils import *
from utils.CodeRetriever import bm25_similarity

if __name__ == '__main__':
    statistics = Counter()
    with open(os.path.join(code_base, 'resources/test_src.json'), 'rb') as reader:
        pathMapping = json.load(reader)

    runner = Defects4jRunner(d4j_proj_base)
   
    # 读取输入数据
    inFile = os.path.join(code_base, 'resources/integration_llm_base_uts_v2.jsonl')
    inputs = []
    with open(inFile, 'r', encoding='utf-8') as reader:
        for line in reader.readlines():
            try:
                inst = json.loads(line.strip())
                inputs.append(inst)
            except JSONDecodeError:
                continue
    
    logger.info(f"Loaded {len(inputs)} input data.")

    assertGenInputs = []
    
    writer = open(os.path.join(code_base, '../../results/rq2_evosuite_baselines/llm_integration_inputs_v2.jsonl'), 'w', encoding='utf-8')
    
    bugIDTestClassCounter = {}

    # 修改多进程入口
    for input in tqdm(inputs):
        # 找到 bugid 和对应的路径
        bugID = input['bug_id']
        if bugID not in bugIDTestClassCounter:
            bugIDTestClassCounter[bugID] = 0
        bugIDTestClassCounter[bugID] +=1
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
        sourceCodeDir = pathMapping[bugID]['src']
        iloc = input['source_file'].find(sourceCodeDir) + 4
        packagePath = input['source_file'][iloc:].split(os.path.sep)[:-1]
        packageName = '.'.join(packagePath)
        arcName = packagePath[0]
        testPackagePath = os.path.sep.join(packagePath)
        importsToAdd = getImportsFromFocalClass(input['focal_class']['text'])
        className = parseClassName(generatedTestClass)
        classStr = f"package {packageName};\n"+ importsToAdd + '\n' + generatedTestClass
        
        newTestFile = os.path.join(f"{code_base}/tmp/{testPackagePath}/{className}.java")
        # if os.path.exists(f"{code_base}/tmp"):
        #     os.removedirs(f"{code_base}/tmp")
        # os.makedirs(os.path.dirname(newTestFile))

        # 写测试类
        writeTestClass(newTestFile, classStr)
        methods = parseMethods(classStr, requiredModifier='@Test')
        
        compressedTestClassOutputDir = f"{code_base}/../../results/rq2_evosuite_baselines/llm_integrated_test_suites"
        if not os.path.exists(compressedTestClassOutputDir):
            os.makedirs(compressedTestClassOutputDir)

        # 制作压缩包
        dir_path = f"{code_base}/tmp/{arcName}"
        output_filename = f"{compressedTestClassOutputDir}/{'-'.join(bugID.split('_'))}f-llm.{bugIDTestClassCounter[bugID]}.tar.bz2"

        logger.info(f"正在压缩: {dir_path} 到 {output_filename}...")

        # 使用tarfile压缩目录
        with tarfile.open(output_filename, "w:bz2") as tar:
            tar.add(dir_path, arcname=arcName)
            # tar.add(dir_path)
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

        for method in correctedMethods:
            # 有测试失败的测试用例，记录为测试断言生成任务的输入
            newInput = pickle.loads(pickle.dumps(input))
            newInput['test_case_signature'] = className + '::'+method['method_name']
            testCaseName = method['method_name']
            newInput['test_case'] = method['method_text']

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
            newInput.pop('generated_test_class')
            writer.write(json.dumps(newInput, ensure_ascii=False) + '\n')
        
        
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
    pass
