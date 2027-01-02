#!/usr/bin/env bash
set -eo pipefail

# 自动获取脚本所在的项目根目录绝对路径
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${PROJECT_ROOT}"

echo "=========================================="
echo "Project Root: ${PROJECT_ROOT}"
echo "=========================================="

# 待评测的 3 个 speak_up 生成文件名
SPEAK_UP_FILES=(
    # "first_round_speak_up-NaiveGenerator-results.jsonl"
    # "first_round_speak_up-RAGGenerator-results.jsonl"
    "first_round_speak_up-FourStepCoTGenerator-results.jsonl"
)

# 循环执行 1 到 5 轮评测
for i in {1..5}; do
    TARGET_DIR="${PROJECT_ROOT}/../results/rq1_effectiveness/run_${i}"

    # 兼容检查：如果目录存在嵌套
    if [ -d "${TARGET_DIR}/run_${i}" ]; then
        TARGET_DIR="${TARGET_DIR}/run_${i}"
    fi

    if [ ! -d "${TARGET_DIR}" ]; then
        echo "⚠️  Directory not found, skipping: ${TARGET_DIR}"
        continue
    fi

    echo ""
    echo ">>>> [Run ${i}/5] Running UTExecutor evaluation -> ${TARGET_DIR}"
    PYTHONPATH="$PROJECT_ROOT/test_execution" "${PY:-python3}" "$PROJECT_ROOT/test_execution/utils/UTExecutor.py" \
        --input_base "${TARGET_DIR}" \
        --output_base "${PROJECT_ROOT}/../../runs/RQ1-single-replay/run_${i}" \
        --files "${SPEAK_UP_FILES[@]}"

    # 切回项目根目录，防止 UTExecutor 改变工作目录影响下一轮
    cd "${PROJECT_ROOT}"
    echo ">>>> [Run ${i}/5] Completed!"
done

echo ""
echo "✅ All 5 runs (1~5) of evaluation have been completed successfully!"
