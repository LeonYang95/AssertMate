import json
import os
import pandas as pd

# 1. 定义文件路径（包含自动推断的两个 speak_up 路径）
base_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results", "logprobs_defects4j_v100")

files = [
    "first_round_speak_up-NaiveGenerator-results-res.json",       # 推断
    "first_round_speak_up-RAGGenerator-results-res.json",         # 推断
    "first_round_speak_up-FourStepCoTGenerator-results-res.json", 
    "first_round_multiple_responses-NaiveGenerator-results-res.json",
    "first_round_multiple_responses-RAGGenerator-results-res.json",
    "first_round_multiple_responses-FourStepCoTGenerator-results-res.json"
]

TOTAL_PAIRS = 667
TOTAL_BUGS = 112

data_records = []

# 2. 读取并解析数据
for file_name in files:
    file_path = os.path.join(base_dir, file_name)
    
    if not os.path.exists(file_path):
        print(f"Warning: 文件不存在跳过 - {file_path}")
        continue
        
    with open(file_path, 'r', encoding='utf-8') as f:
        res = json.load(f)
        
    # 从文件名中解析策略与生成器类型
    strategy = "Multiple Responses (Confidence)" if "multiple_responses" in file_name else "Speak Up (Base)"
    generator = file_name.split('-')[1].replace('Generator', '') # Naive, RAG, FourStepCoT
    
    # 提取指标并计算绝对数量
    detected_bugs_count = len(res.get("detected_bugs", []))
    
    data_records.append({
        "Generator": generator,
        "Strategy": strategy,
        "Compile Rate": f"{res.get('compile_rate', 0):.2%}",
        "Pass Rate": f"{res.get('pass_rate', 0):.2%}",
        "Accuracy": f"{res.get('accuracy', 0):.2%}",
        "Bugs Detected": f"{detected_bugs_count} / {TOTAL_BUGS}",
        "Bugs Hit Rate": f"{(detected_bugs_count/TOTAL_BUGS):.2%}" if TOTAL_BUGS else "0%",
        "Raw Compile Rate": res.get('compile_rate', 0),
        "Raw Pass Rate": res.get('pass_rate', 0),
        "Raw Accuracy": res.get('accuracy', 0),
    })

# 3. 构建并展示基础对比表格
df = pd.DataFrame(data_records)

# 调整列顺序用于展示
display_cols = ["Generator", "Strategy", "Compile Rate", "Pass Rate", "Accuracy", "Bugs Detected", "Bugs Hit Rate"]
print("="*80)
print(" 📊 测试生成指标对比表格")
print("="*80)
print(df[display_cols].to_string(index=False))
print("\n")


# 4. 置信度重排序效果分析 (Multiple Responses vs Speak Up)
print("="*80)
print(" 📈 置信度重排序 (Confidence Re-ranking) 提升分析")
print("="*80)

# 通过透视表计算差值
pivot_df = df.pivot(index="Generator", columns="Strategy", values=["Raw Compile Rate", "Raw Pass Rate", "Raw Accuracy"])

if "Multiple Responses (Confidence)" in pivot_df.columns.levels[1] and "Speak Up (Base)" in pivot_df.columns.levels[1]:
    analysis_records = []
    for gen in pivot_df.index:
        comp_diff = pivot_df.loc[gen, ("Raw Compile Rate", "Multiple Responses (Confidence)")] - pivot_df.loc[gen, ("Raw Compile Rate", "Speak Up (Base)")]
        pass_diff = pivot_df.loc[gen, ("Raw Pass Rate", "Multiple Responses (Confidence)")] - pivot_df.loc[gen, ("Raw Pass Rate", "Speak Up (Base)")]
        acc_diff = pivot_df.loc[gen, ("Raw Accuracy", "Multiple Responses (Confidence)")] - pivot_df.loc[gen, ("Raw Accuracy", "Speak Up (Base)")]
        
        analysis_records.append({
            "Generator": gen,
            "Δ Compile Rate": f"{comp_diff:+.2%}",
            "Δ Pass Rate": f"{pass_diff:+.2%}",
            "Δ Accuracy": f"{acc_diff:+.2%}"
        })
        
    diff_df = pd.DataFrame(analysis_records)
    print("下表展示了使用多采样和置信度重排序后，各项指标的绝对百分点提升（正数为提升，负数为下降）：")
    print("-" * 60)
    print(diff_df.to_string(index=False))
else:
    print("数据不足，无法计算置信度差异（可能是部分文件未找到）。")

print("="*80)