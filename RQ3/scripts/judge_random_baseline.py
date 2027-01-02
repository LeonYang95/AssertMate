import argparse
from pathlib import Path

from rq3_data import AGENTS, FIELDS, add_results_args, populations, read_ids, read_result, result_path
import numpy as np

class RandomBaselineAnalyzer:
    def __init__(self, universe_ids, random_seed=42):
        self.universe_ids = sorted({str(uid) for uid in universe_ids})
        self.total_samples = len(self.universe_ids)
        self.rng = np.random.default_rng(seed=random_seed)
        
    def analyze_against_random(self, judge_ids_list, candidate_ids_lists, n_iterations=10000):
        """
        计算理论随机基线并执行蒙特卡洛模拟
        :param judge_ids_list: Judge 成功的 ID 列表
        :param candidate_ids_lists: 一个包含多个列表的列表，代表所有候选 Agent 的成功 ID
        """
        judge_set = set([str(uid) for uid in judge_ids_list]).intersection(self.universe_ids)
        candidate_sets = [set([str(uid) for uid in ids]).intersection(self.universe_ids) for ids in candidate_ids_lists]
        num_candidates = len(candidate_sets)
        
        expected_successes = 0.0
        sample_probs = []
        
        # 1. 计算每个样本的随机成功概率 和 理论期望
        for uid in self.universe_ids:
            # 该样本在候选池中有几个 Agent 做对了？
            success_count = sum(1 for c_set in candidate_sets if uid in c_set)
            # 随机选中的概率
            prob = success_count / num_candidates
            expected_successes += prob
            sample_probs.append(prob)
            
        expected_rate = (expected_successes / self.total_samples) * 100
        actual_successes = len(judge_set)
        actual_rate = (actual_successes / self.total_samples) * 100
        
        # 2. 蒙特卡洛模拟 (Monte Carlo Simulation) 计算 p-value
        # 模拟 10,000 个“掷骰子”的瞎猜法官
        simulated_success_counts = self.rng.binomial(n=1, p=sample_probs, size=(n_iterations, self.total_samples))
        simulated_totals = np.sum(simulated_success_counts, axis=1)
        
        # 计算 p-value: 随机法官的表现达到或超过实际 Judge 表现的概率
        # 加 1 是为了拉普拉斯平滑（极端情况下 p 不为绝对的 0）
        p_value = (np.sum(simulated_totals >= actual_successes) + 1) / (n_iterations + 1)
        
        return {
            "actual_successes": actual_successes,
            "actual_rate": actual_rate,
            "expected_successes": expected_successes,
            "expected_rate": expected_rate,
            "net_gain_vs_random": actual_successes - expected_successes,
            "p_value": p_value
        }


def main():
    parser = argparse.ArgumentParser(description="Compare Judge against uniform choice among the three agents.")
    add_results_args(parser, single=True)
    parser.add_argument("--judge-file", type=Path, help="Explicit per-ID Judge evaluation JSON")
    args = parser.parse_args()
    path = args.judge_file or result_path("Judge", args.run, args.results)
    try:
        _, kept, bugs, _ = populations()
        judge = read_result(path)[1]
        candidates = [read_ids(name, args.run, args.results) for name in AGENTS]
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Run {args.run} | Judge: {path} | adjusted PR | 10000 simulations, seed 42")
    for metric_name in FIELDS:
        universe = bugs if metric_name == "BDR" else kept
        print(f"\n[{metric_name} Analysis]")
        analyzer = RandomBaselineAnalyzer(universe)
        res = analyzer.analyze_against_random(judge[metric_name], [agent[metric_name] for agent in candidates])

        print(f"  [Theoretical Random Baseline]")
        print(f"    Expected Successes: {res['expected_successes']:.2f} / {len(universe)}")
        print(f"    Expected Rate:      {res['expected_rate']:.2f}%")
        print(f"  ----------------------------------------")
        print(f"  [Actual Judge Performance]")
        print(f"    Actual Successes:   {res['actual_successes']} / {len(universe)}")
        print(f"    Actual Rate:        {res['actual_rate']:.2f}%")
        print(f"  ----------------------------------------")
        print(f"  [Comparison]")
        print(f"    Net Gain over Random: {res['net_gain_vs_random']:+.2f} samples")
        sig_star = "***" if res['p_value'] < 0.001 else "**" if res['p_value'] < 0.01 else "*" if res['p_value'] < 0.05 else "n.s."
        print(f"    Monte Carlo p-value:  {res['p_value']:.4e} ({sig_star})")

if __name__ == "__main__":
    main()