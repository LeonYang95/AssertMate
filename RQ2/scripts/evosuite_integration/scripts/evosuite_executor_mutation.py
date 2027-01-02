import os
import subprocess
from multiprocessing import Pool
from loguru import logger
from tqdm import tqdm


code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../'))
debug = False
projects = [
    'Chart',
    'Cli',
    'Closure',
    'Codec',
    'Collections',
    'Compress',
    'Csv',
    'Jsoup',
    'Lang',
    'Math',
    'Mockito',
    'Time'
]

exclusions =['Mockito_1']

def run(project):
    try:
        while True:
            cmd = f"run_mutation.pl -p {project} -d {code_base}/../../results/rq2_evosuite_baselines/evosuite-test-suites/ -o {code_base}/../../results/rq2_evosuite_baselines/evosuite-execution-reports/origin_1104/{project}"
            res = subprocess.run(cmd, shell=True, stderr=subprocess.PIPE, stdout=subprocess.PIPE)
            if res.returncode!=0:
                logger.info("Failed when mutation testing.")
                outputs = res.stdout.decode('utf-8')
                print(outputs)
                lines = outputs.split('\n')
                lines.reverse()
                for line in lines:
                    if line.startswith('Executing test suite: '):
                        failed_package = line.split()[-1]
                        print(failed_package)
                        test_suite_path = f"{code_base}/../../results/rq2_evosuite_baselines/evosuite-test-suites/{failed_package}"
                        if os.path.exists(test_suite_path):
                            os.remove(test_suite_path)
                        else:
                            logger.error(f'Unknown test suite {test_suite_path}, please check!')
                        logger.info(f"Test suite {failed_package} failed in execution, removing.")
                        break
            else:
                logger.info(f"Project {project} finished.")
                break
    except:
        pass


def run_original(project):
    try:
        while True:
            cmd = f"run_mutation.pl -p {project} -d {code_base}/../../results/rq2_evosuite_baselines/evosuite-test-suites -o {code_base}/../../results/rq2_evosuite_baselines/evosuite-execution-reports/origin_1104/{project} -t /tmp/origin_1104"
            res = subprocess.run(cmd, shell=True, stderr=subprocess.PIPE, stdout=subprocess.PIPE)
            if res.returncode!=0:
                logger.info("Failed when mutation testing.")
                outputs = res.stdout.decode('utf-8')
                print(outputs)
                lines = outputs.split('\n')
                lines.reverse()
                for line in lines:
                    if line.startswith('Executing test suite: '):
                        failed_package = line.split()[-1]
                        print(failed_package)
                        test_suite_path = f"{code_base}/../../results/rq2_evosuite_baselines/evosuite-test-suites/{failed_package}"
                        if os.path.exists(test_suite_path):
                            os.remove(test_suite_path)
                        else:
                            logger.error(f'Unknown test suite {test_suite_path}, please check!')
                        logger.info(f"Test suite {failed_package} failed in execution, removing.")
                        break
            else:
                logger.info(f"Project {project} finished.")
                break
    except:
        pass

# 执行命令
if __name__ == "__main__":
    with Pool() as pool:
        results = pool.map(run_original, projects)
    # run_original('Chart')
    covered_mutants = 0
    killed_mutants =0
    for project in projects:
        print(project)
        mutation_res_file = f"{code_base}/../../results/rq2_evosuite_baselines/evosuite-execution-reports/origin_1104/{project}/mutation"
        if not os.path.exists(mutation_res_file):
            logger.error(f"{project} has no execution report.")
            continue
        with open(mutation_res_file,'r',encoding='utf-8') as f:
            f.readline()
            for line in f.readlines():
                # project_id,version_id,test_suite_source,test_id,mut_generated,mut_excluded,mut_covered,mut_killed
                # Chart,6f,evosuite,3,38,0,2,1

                project, bug_id, _, test_id, mutants_generated ,_,mutants_covered, mutants_killed= line.strip().split(',')
                if mutants_generated != '-':
                    covered_mutants += int(mutants_covered)
                    killed_mutants  += int(mutants_killed)
    print(f'Mutation Score: {killed_mutants} / {covered_mutants} = {killed_mutants/covered_mutants}')

        