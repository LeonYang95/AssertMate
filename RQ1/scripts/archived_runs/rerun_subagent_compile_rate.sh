#!/usr/bin/env bash
set -e

# 自动获取脚本所在的项目根目录绝对路径
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "${PROJECT_ROOT}"

echo "=========================================="
echo "Project Root: ${PROJECT_ROOT}"
echo "=========================================="
echo "This script will re-run UTExecutor on the 3 sub-agent JSONL files"
echo "across all 5 rerun directories to add compile_rate to the res.json files."
echo "=========================================="

# 待评测的 3 个 sub-agent 文件名
SUBAGENT_FILES=(
    "first_round_multiple_responses-NaiveGenerator-results.jsonl"
    "first_round_multiple_responses-RAGGenerator-results.jsonl"
    "first_round_multiple_responses-FourStepCoTGenerator-results.jsonl"
)

# 循环执行 1 到 5 轮评测
for i in {1..5}; do
    TARGET_DIR="${PROJECT_ROOT}/results/rq1_effectiveness/run_${i}"

    # 兼容检查：如果目录存在嵌套
    if [ -d "${TARGET_DIR}/run_${i}" ]; then
        TARGET_DIR="${TARGET_DIR}/run_${i}"
    fi

    if [ ! -d "${TARGET_DIR}" ]; then
        echo "⚠️  Directory not found, skipping: ${TARGET_DIR}"
        continue
    fi

    echo ""
    echo ">>>> [Run ${i}/5] Re-running UTExecutor evaluation -> ${TARGET_DIR}"
    echo "    Processing files:"
    for f in "${SUBAGENT_FILES[@]}"; do
        echo "      - $f"
    done
    echo ""

    # 备份原有的 res.json 文件（可选，防止覆盖）
    for f in "${SUBAGENT_FILES[@]}"; do
        RES_FILE="${TARGET_DIR}/${f%.jsonl}-res.json"
        if [ -f "$RES_FILE" ]; then
            BACKUP_FILE="${RES_FILE}.backup"
            echo "    Backing up: $(basename $RES_FILE) -> $(basename $BACKUP_FILE)"
            cp "$RES_FILE" "$BACKUP_FILE"
        fi
    done

    # 运行 UTExecutor
    PYTHONPATH="$PROJECT_ROOT/scripts/test_execution" python "$PROJECT_ROOT/scripts/test_execution/utils/UTExecutor.py" \
        --input_base "${TARGET_DIR}" \
        --files "${SUBAGENT_FILES[@]}"

    # 切回项目根目录，防止 UTExecutor 改变工作目录影响下一轮
    cd "${PROJECT_ROOT}"
    echo ">>>> [Run ${i}/5] Completed!"
done

echo ""
echo "✅ All 5 runs (1~5) of sub-agent evaluation have been completed successfully!"
echo ""
echo "Summary of updated res.json files:"
for i in {1..5}; do
    TARGET_DIR="${PROJECT_ROOT}/results/rq1_effectiveness/run_${i}"
    if [ -d "${TARGET_DIR}/run_${i}" ]; then
        TARGET_DIR="${TARGET_DIR}/run_${i}"
    fi
    if [ -d "${TARGET_DIR}" ]; then
        echo ""
        echo "=== run_${i} ==="
        for f in "${SUBAGENT_FILES[@]}"; do
            RES_FILE="${TARGET_DIR}/${f%.jsonl}-res.json"
            if [ -f "$RES_FILE" ]; then
                COMPILE_RATE=$(python3 -c "import json; d=json.load(open('$RES_FILE')); print(d.get('compile_rate', 'N/A'))")
                echo "  $(basename $RES_FILE): compile_rate=${COMPILE_RATE}"
            fi
        done
    fi
done
