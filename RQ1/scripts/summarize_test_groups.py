import os
import json
import hashlib
import argparse
from collections import defaultdict

def get_test_case_groups(jsonl_path, group_strategy):
    """
    读取原始 jsonl 文件，基于指定的策略 (fm_tp 或 fm) 
    将不同 assertion 的 id 聚类到同一个 Test Case 组中。
    """
    group_to_ids = defaultdict(list)
    try:
        with open(jsonl_path, 'r', encoding='utf-8') as f:
            for line in f:
                if not line.strip(): 
                    continue
                data = json.loads(line)
                idx = data.get('id')
                
                # 获取 FM 和 TP，若缺失则默认为空字符串
                fm = data.get('focal_method', '')
                tp = data.get('test_prefix', '')
                
                # 根据策略选择用于哈希的字符串
                if group_strategy == 'fm':
                    key_string = fm
                else:
                    key_string = fm + tp
                
                # 生成唯一哈希值作为 Test Case 的标识
                group_key = hashlib.md5(key_string.encode('utf-8')).hexdigest()
                group_to_ids[group_key].append(idx)
    except Exception as e:
        raise ValueError(f"{jsonl_path}: {e}") from e
        
    return group_to_ids

def calculate_average(group_strategy):
    # 结果的根目录
    base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '../results/rq1_effectiveness'))
    
    run_dirs = [os.path.join(base_dir, f"run_{n}") for n in range(1, 6)]

    if not run_dirs:
        print(f"⚠️  警告: 在 {base_dir} 下未找到匹配的目录 run_*")
        return
        
    strategy_display = "FM + TP" if group_strategy == 'fm_tp' else "仅 FM"
    print(f"🔍 成功找到 {len(run_dirs)} 次运行结果目录...")
    print(f"⚙️  当前 PR 统计策略: 按 {strategy_display} 聚类 (pass test / total test)")

    # UTExecutor 生成的 4 个结果 JSON 文件名
    target_files = [
        "first_round_multiple_responses-NaiveGenerator-results-res.json",
        "first_round_multiple_responses-RAGGenerator-results-res.json",
        "first_round_multiple_responses-FourStepCoTGenerator-results-res.json",
        "verdict_final-multiple-results-with-confidence-individual-reranked-res.json"
    ]
    
    # 用于收集每种方法的指标数据
    metrics_collected = defaultdict(lambda: defaultdict(list))
    
    # 遍历所有运行轮次
    for run_dir in run_dirs:
        for file_name in target_files:
            res_path = os.path.join(run_dir, file_name)
            jsonl_name = file_name.replace('-res.json', '.jsonl')
            jsonl_path = os.path.join(run_dir, jsonl_name)
            
            if not os.path.isfile(res_path) or not os.path.isfile(jsonl_path):
                raise FileNotFoundError(f'{res_path} / {jsonl_path}')
            else:
                # 1. 解析原始 JSONL 文件，完成 Test Case 聚类
                group_to_ids = get_test_case_groups(jsonl_path, group_strategy)
                
                try:
                    with open(res_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        passed_ids = set(data['passed_ids'])
                        
                        # 记录 Accuracy 和 Bug 检出数据 (保持不变)
                        metrics_collected[file_name]['accuracy'].append(data['accuracy'])
                        metrics_collected[file_name]['detected_bugs'].append(len(data['detected_bugs']))
                        
                        # 2. 计算全新的 Pass Rate (PR): Test-Case 级别
                        total_tc = len(group_to_ids)
                        passed_tc = 0
                        
                        if total_tc > 0:
                            for group_key, ids in group_to_ids.items():
                                # 只要有一个 assertion 成功，即视为该 Test Case 成功
                                if any(i in passed_ids for i in ids):
                                    passed_tc += 1
                                    
                            tc_pass_rate = passed_tc / total_tc
                            
                            # 将重构后的 PR 记录下来
                            metrics_collected[file_name]['pass_rate'].append(tc_pass_rate)
                            
                except Exception as e:
                    raise ValueError(f"{res_path}: {e}") from e

    # 打印排版
    print("\n" + "="*115)
    print(f"{'模型/方法 (Method)':<35} | {'平均准确率 (Acc)':<14} | {'平均通过率 (PR)':<14} | {'平均检出Bug数':<12} | {'检出Bug率(/112)':<15}")
    print("-" * 115)
    
    for file_name in target_files:
        if not metrics_collected[file_name]:
            continue
            
        acc_list = metrics_collected[file_name]['accuracy']
        pass_list = metrics_collected[file_name]['pass_rate']
        bugs_list = metrics_collected[file_name]['detected_bugs']
        
        # 计算各项平均值
        avg_acc = sum(acc_list) / len(acc_list) if acc_list else 0
        avg_pass = sum(pass_list) / len(pass_list) if pass_list else 0
        avg_bugs = sum(bugs_list) / len(bugs_list) if bugs_list else 0
        
        # Bug 检出率依然按 112 计算
        bug_detection_rate = avg_bugs / 112.0
        
        # 简化名称以便打印展示
        display_name = file_name.replace('first_round_multiple_responses-', '')\
                                .replace('-results-res.json', '')\
                                .replace('verdict_final-multiple-results-with-confidence-individual-', 'Judge-Verdict-')\
                                .replace('-res.json', '')
        
        print(f"{display_name:<35} | {avg_acc:>13.2%} | {avg_pass:>13.2%} | {avg_bugs:>10.1f} 个 | {bug_detection_rate:>13.2%}")
    
    print("="*115)
    print(f"💡 统计说明：")
    print(f"   * 通过率 (PR)：已替换为 Test-Case 级别 ({strategy_display})，公式为 pass_test / total_test。")
    print(f"   * Bug 检出率：计算公式保持不变 (avg_bugs / 112)。")

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="评估 LLM Assertion 生成的结果，并计算平均值。")
    parser.add_argument(
        '--group_by', 
        type=str, 
        choices=['fm_tp', 'fm'], 
        default='fm',
        help="指定 Test Case 聚类方式：'fm_tp' 表示 (Focal Method + Test Prefix)，'fm' 表示仅依据 Focal Method。"
    )
    
    args = parser.parse_args()
    calculate_average(args.group_by)