#!/bin/bash

# 循环执行 3 次
for i in {1}
do
    echo "=================================================="
    echo "*****Processing $i..."
    echo "=================================================="

    # 为了避免输出结果互相覆盖，在 output-dir 后面追加了 _run_$i
    python scripts/first_round_from_jsonl.py \
        --input-file ../supplementary_analysis/rq3_probability_based_reranking/results/logprobs_defects4j_v100/first_round_multiple_responses-NaiveGenerator-results.jsonl \
        --output-dir ../RQ1/results/rerun_multi_run_$i \
        --config-file config/basic_config.yaml \
        --multiple \
        --num-responses 5
        
    echo "✔ 第 $i 次运行完成！结果已保存至 ../RQ1/results/rerun_multi_run_$i"
    echo ""
done

echo "🎉 所有 3 次任务均已独立执行完毕！"