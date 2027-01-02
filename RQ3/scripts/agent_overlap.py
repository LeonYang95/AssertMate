import argparse
from pathlib import Path

from rq3_data import AGENTS, ROOT, add_results_args, ensure_output, read_ids

import matplotlib.pyplot as plt
from matplotlib_venn import venn3

def analyze_and_plot_venn(cga_set, raga_set, cota_set, metric_name, output_filename, n):
    """
    计算三个集合的交并补关系，打印结果并绘制/保存韦恩图
    """
    print(f"\n" + "="*50)
    print(f"🚀 开始分析指标: {metric_name}")
    print("="*50)
    
    # 集合运算（正交分析）
    union_all = cga_set | raga_set | cota_set
    intersection_all = cga_set & raga_set & cota_set

    unique_cga = cga_set - (raga_set | cota_set)
    unique_raga = raga_set - (cga_set | cota_set)
    unique_cota = cota_set - (cga_set | raga_set)

    cga_raga_only = (cga_set & raga_set) - cota_set
    cga_cota_only = (cga_set & cota_set) - raga_set
    raga_cota_only = (raga_set & cota_set) - cga_set

    # 打印分析结果
    print("🎯 基础统计:")
    print(f"  CGA (Naive) 成功数: {len(cga_set)}")
    print(f"  RAGA 成功数: {len(raga_set)}")
    print(f"  CoTA 成功数: {len(cota_set)}")
    print("\n📊 交叉与正交分析:")
    print(f"  三者并集 (Total Unique IDs): {len(union_all)}")
    print(f"  三者交集 (Achieved by ALL three): {len(intersection_all)}")
    print("-" * 30)
    print(f"  仅 CGA 成功 (Unique to CGA): {len(unique_cga)}")
    print(f"  仅 RAGA 成功 (Unique to RAGA): {len(unique_raga)}")
    print(f"  仅 CoTA 成功 (Unique to CoTA): {len(unique_cota)}")
    print("-" * 30)
    print(f"  CGA 和 RAGA 成功，但 CoTA 失败: {len(cga_raga_only)}")
    print(f"  CGA 和 CoTA 成功，但 RAGA 失败: {len(cga_cota_only)}")
    print(f"  RAGA 和 CoTA 成功，但 CGA 失败: {len(raga_cota_only)}")
    print("="*50)

    # 绘制韦恩图
    plt.figure(figsize=(10, 8))
    
    # 如果三个集合都是空的，防止venn3报错
    if len(union_all) == 0:
        print(f"⚠️ {metric_name} 的数据全部为空，跳过绘图。")
        plt.close()
        return

    venn = venn3(
        subsets=(cga_set, raga_set, cota_set),
        set_labels=('CGA (Naive)', 'RAGA', 'CoTA')
    )

    plt.title(f'Venn Diagram of {metric_name} (n={n})', fontsize=16)

    # 保存图片
    plt.savefig(output_filename, dpi=300, bbox_inches='tight')
    print(f"✅ 韦恩图已成功绘制并保存为: {output_filename}")
    plt.close()



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Plot the three RQ3 agents' success sets.")
    add_results_args(parser, single=True)
    parser.add_argument("--output", type=Path, default=ROOT / "runs/RQ3/figs")
    args = parser.parse_args()
    try:
        records = [read_ids(method, args.run, args.results) for method in AGENTS]
        output = ensure_output(args.output) / f"run_{args.run}"
        output.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    for metric, label, filename, n in [
        ("BDR", "Detected Bugs", "venn_detected_bugs.png", 112),
        ("CSR", "Compilation Passed", "venn_compilation_passed.png", 646),
        ("PR", "Adjusted Passes", "venn_test_passed.png", 646),
    ]:
        analyze_and_plot_venn(*(agent[metric] for agent in records), label, output / filename, n)
