import os
import subprocess
from multiprocessing import Pool
from loguru import logger
from tqdm import tqdm


code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))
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


def summary_bug_detection_results():
    results = []
    identified_bugs = set()
    by_assertions = set()
    with open(os.path.join(code_base, '../../results/rq2_evosuite_baselines/evosuite-execution-reports/chatassert_integrated/bug_detection'), 'r',
              encoding='utf-8') as reader:
        reader.readline()
        for line in reader.readlines():
            results.append(line.strip())

    for line in results:
        project, bug_id, _, _, _, num_failed = line.strip().split(',')
        if num_failed not in ['-', '0']:
            identified_bugs.add(f"{project}_{bug_id[:-1]}")
            logger.info(f'Investigating {project}_{bug_id}')
            log_file = os.path.join(code_base,
                                    f"../../results/rq2_evosuite_baselines/evosuite-execution-reports/chatassert_integrated/bug_detection_log/{project}/evosuite/{bug_id.replace('f', 'b')}.1.trigger.log")
            if not os.path.exists(log_file):
                logger.error(f'Log file {log_file} not found')
                continue
            else:
                with open(log_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                    if 'junit.framework.AssertionFailedError' in content:
                        by_assertions.add(f"{project}_{bug_id[:-1]}")
                pass

            pass
        else:
            continue
    logger.info(f'Identified {len(identified_bugs)} bugs.')
    logger.info(f"{len(by_assertions)} bugs by assertion errors.")
    logger.info(' '.join(by_assertions))
    logger.info(' '.join(identified_bugs))


def run(project):
    try:
        cmd = f"run_bug_detection.pl -p {project} -d {code_base}/../../results/rq2_evosuite_baselines/evosuite-test-suites/chatassert_dc_7b_integrated -o {code_base}/../../results/rq2_evosuite_baselines/chatassert_dc_7b_integrated-execution-reports/chatassert_integrated/{project} -t /data/yanglin/chatassert_dc7b_rq2_csr"
        res = subprocess.run(cmd, shell=True)
    except:
        pass

# 执行命令
if __name__ == "__main__":
    # with Pool() as pool:
    #     results = pool.map(run, projects)
    total = 0
    num_broken = 0
    bugs_detected = set()
    for project in projects:
        print(project)
        detection_res_file = f"{code_base}/../../results/rq2_evosuite_baselines/chatassert_dc_7b_integrated-execution-reports/chatassert_integrated/{project}/bug_detection"
        if not os.path.exists(detection_res_file):
            logger.error(f"{project} has no execution report.")
            continue
        # with open(detection_res_file,'r',encoding='utf-8') as f:
        #     f.readline()
        #     for line in f.readlines():
        #         project, bug_id, _, _, _, num_failed = line.strip().split(',')
        #         if num_failed == '1':
        #             bugs_detected.append(1)
        with open(detection_res_file,'r',encoding='utf-8') as f:
            f.readline()
            for line in f.readlines():
                total +=1
                project, bug_id, _, test_id, res, num_failed = line.strip().split(',')
                if res == 'Broken':
                    num_broken+=1
                if num_failed == '1':
                    # bugs_detected.append(1)
                    logger.info(f'Investigating {project}_{bug_id}')
                    log_file = os.path.join(code_base,
                                            f"../../results/rq2_evosuite_baselines/chatassert_dc_7b_integrated-execution-reports/chatassert_integrated/{project}/bug_detection_log/{project}/evosuite/{bug_id.replace('f', 'b')}.{test_id}.trigger.log")
                    if not os.path.exists(log_file):
                        logger.error(f'Log file {log_file} not found')
                        continue
                    else:
                        with open(log_file, 'r', encoding='utf-8') as f:
                            content = f.read()
                            if 'junit.framework.AssertionFailedError' in content:
                                bugs_detected.add(f"{project}_{bug_id[:-1]}")
                            # else:
                            #     print(content)
                        pass
    print(len(bugs_detected))
    print(f'Compilation success rate: {total-num_broken} / {total} = {1-num_broken/total}')
    # summary_bug_detection_results()

        