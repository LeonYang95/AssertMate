import json
import argparse
from pathlib import Path
import numpy as np
import scipy.stats as stats
from statsmodels.stats.contingency_tables import mcnemar
from statsmodels.stats.multitest import multipletests
import warnings

# 忽略 bootstrap 中因样本全零（如 BDR 为 0）导致的低方差警告
warnings.filterwarnings("ignore")

# ==========================================
# 1. 统计评估引擎类 (Statistical Evaluator)
# ==========================================
class AcademicStatisticalEvaluator:
    def __init__(self, random_seed=42):
        self.random_seed = random_seed
        self.rng = np.random.default_rng(seed=self.random_seed)

    def bootstrap_ci(self, binary_data, n_resamples=10000, confidence_level=0.95):
        # 针对某方法全错的情况（如某些 Baseline 的 BDR 为 0）
        if np.all(binary_data == 0):
            return {'point_estimate': 0.0, 'ci_lower': 0.0, 'ci_upper': 0.0}
            
        data = (binary_data,)
        res = stats.bootstrap(data, np.mean, n_resamples=n_resamples, 
                              confidence_level=confidence_level,
                              method='BCa', random_state=self.rng)
        
        return {
            'point_estimate': np.mean(binary_data),
            'ci_lower': res.confidence_interval.low,
            'ci_upper': res.confidence_interval.high
        }

    def bootstrap_absolute_improvement_ci(self, data_proposed, data_baseline, n_resamples=10000, confidence_level=0.95):
        def difference_mean(prop, base):
            return np.mean(prop) - np.mean(base)

        point_estimate_pp = difference_mean(data_proposed, data_baseline) * 100
        
        if np.all(data_proposed == data_baseline):
            return {'absolute_improvement_pp': 0.0, 'ci_lower_pp': 0.0, 'ci_upper_pp': 0.0}

        data = (data_proposed, data_baseline)
        res = stats.bootstrap(data, difference_mean, n_resamples=n_resamples, 
                              confidence_level=confidence_level, paired=True,
                              method='BCa', random_state=self.rng)
        
        return {
            'absolute_improvement_pp': point_estimate_pp,
            'ci_lower_pp': res.confidence_interval.low * 100,
            'ci_upper_pp': res.confidence_interval.high * 100
        }

    def paired_mcnemar_test(self, data_proposed, data_baseline):
        a = np.sum((data_proposed == 1) & (data_baseline == 1))
        b = np.sum((data_proposed == 1) & (data_baseline == 0))
        c = np.sum((data_proposed == 0) & (data_baseline == 1))
        d = np.sum((data_proposed == 0) & (data_baseline == 0))
        
        table = [[a, b], [c, d]]
        
        # 论文标准：连续性校正
        result = mcnemar(table, exact=False, correction=True)
        return {'statistic': result.statistic, 'p_value': result.pvalue, 'table': table}

    def apply_holm_bonferroni(self, p_values_dict, alpha=0.05):
        names = list(p_values_dict.keys())
        p_vals = [p_values_dict[n] for n in names]
        
        reject, pvals_corrected, _, _ = multipletests(p_vals, alpha=alpha, method='holm')
        
        return {name: {'p_val': p_vals[i], 'adj_p_val': pvals_corrected[i], 'sig': reject[i]} 
                for i, name in enumerate(names)}

# ==========================================
# 2. 数据处理与执行主逻辑
# ==========================================
def load_universe_ids(filepath):
    """加载全集ID，统一转为字符串以作安全匹配"""
    with open(filepath, 'r') as f:
        return [line.strip() for line in f if line.strip()]

def load_json_ids(filepath, field_name):
    """提取 JSON 中对应字段的 ID，统一转为字符串"""
    with open(filepath, encoding="utf-8") as f:
        return [str(item) for item in json.load(f)[field_name]]


def build_binary_array(universe, target_ids):
    """基于全集构建 0/1 数组"""
    target_set = set(target_ids)
    return np.array([1 if uid in target_set else 0 for uid in universe])

def main():
    parser = argparse.ArgumentParser(description="Paired confidence intervals on RQ1 per-instance results")
    parser.add_argument("--run", type=int, default=1, choices=range(1, 6))
    args = parser.parse_args()
    rq1 = Path(__file__).resolve().parents[1]
    base = rq1 / "results/rq1_effectiveness/per_instance"
    method = f"AssertMate-run{args.run}"
    ASSERTMATE_PATH = base / f"{method}-ids.json"
    BASELINES = {m: base / f"{m}-ids.json" for m in ("EditAS", "RetriGen", "ChatAssert-proper")}
    with (base / f"{method}.jsonl").open(encoding="utf-8") as f:
        fmtp_universe = [str(json.loads(line)["id"]) for line in f]
    if len(set(fmtp_universe)) != 646 or len(fmtp_universe) != 646:
        raise ValueError("Expected 646 distinct evaluation IDs")
    for name in BASELINES:
        with (base / f"{name}.jsonl").open(encoding="utf-8") as f:
            if {str(json.loads(line)["id"]) for line in f} != set(fmtp_universe):
                raise ValueError(f"{name}: inconsistent evaluation IDs")
    bug_universe = load_universe_ids(rq1.parent / "datasets/human_written_prefixes/evaluation/RQ1_bug_ids.txt")
    print(f"{method}, {len(fmtp_universe)} pairs, {len(bug_universe)} bugs")

    evaluator = AcademicStatisticalEvaluator()

    # 要评估的三个指标及对应的 JSON 字段和全集
    metrics = {
        "CSR": {"field": "compiled_ids", "universe": fmtp_universe},
        "PR":  {"field": "passed_ids", "universe": fmtp_universe},
        "BDR": {"field": "detected_bugs", "universe": bug_universe}
    }

    for metric_name, cfg in metrics.items():
        print("="*60)
        print(f"=== Metric: {metric_name} ===")
        print("="*60)
        
        field = cfg["field"]
        universe = cfg["universe"]
        
        # 提取 AssertMate 数据
        am_ids = load_json_ids(ASSERTMATE_PATH, field)
        am_binary = build_binary_array(universe, am_ids)
        
        # 计算 AssertMate 的 95% CI
        am_ci = evaluator.bootstrap_ci(am_binary)
        print(f"[AssertMate Absolute Performance]")
        print(f"Score: {am_ci['point_estimate']*100:.2f}% | 95% CI: [{am_ci['ci_lower']*100:.2f}%, {am_ci['ci_upper']*100:.2f}%]\n")
        
        mcnemar_pvals_raw = {}
        
        for base_name, base_path in BASELINES.items():
            base_ids = load_json_ids(base_path, field)
            base_binary = build_binary_array(universe, base_ids)
            
            # 1. 计算 Baseline 本身的 95% CI
            base_ci = evaluator.bootstrap_ci(base_binary)
            
            # 2. 计算 提升 (Absolute Improvement) 和 CI
            imp_ci = evaluator.bootstrap_absolute_improvement_ci(am_binary, base_binary)
            
            # 3. 进行 McNemar Test
            mcnemar_res = evaluator.paired_mcnemar_test(am_binary, base_binary)
            mcnemar_pvals_raw[base_name] = mcnemar_res['p_value']
            
            print(f"[{base_name} baseline]")
            print(f"  Score: {base_ci['point_estimate']*100:.2f}% | 95% CI: [{base_ci['ci_lower']*100:.2f}%, {base_ci['ci_upper']*100:.2f}%]")
            print(f"  Absolute Improvement (AssertMate vs {base_name}): {imp_ci['absolute_improvement_pp']:.2f} pp")
            print(f"  Improvement 95% CI: [{imp_ci['ci_lower_pp']:.2f} pp, {imp_ci['ci_upper_pp']:.2f} pp]")
            print(f"  McNemar Contingency Table (a=both, b=AM win, c=Base win, d=both fail): {mcnemar_res['table']}")
            print(f"  McNemar p-value (uncorrected): {mcnemar_res['p_value']:.4e}\n")
            
        # 4. 对该指标应用 Holm-Bonferroni p-value 校正
        holm_results = evaluator.apply_holm_bonferroni(mcnemar_pvals_raw)
        
        print(f"[Significance Testing Results for {metric_name} (Holm-Bonferroni adjusted)]")
        for base_name, res in holm_results.items():
            sig_star = "***" if res['adj_p_val'] < 0.001 else "**" if res['adj_p_val'] < 0.01 else "*" if res['adj_p_val'] < 0.05 else "n.s."
            print(f"  AssertMate vs {base_name}: p_adj = {res['adj_p_val']:.4e} ({sig_star})")
        print("\n")

if __name__ == "__main__":
    main()