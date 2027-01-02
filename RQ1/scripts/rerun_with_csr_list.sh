#!/bin/bash
set -eo pipefail

# ==========================================
# Configuration
# ==========================================
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UT_PROJECT_ROOT="$PROJECT_ROOT/test_execution"
SCRIPT_UT="$UT_PROJECT_ROOT/utils/UTExecutor.py"

# Files to evaluate with UTExecutor
UT_FILES=(
    "first_round_multiple_responses-NaiveGenerator-results.jsonl"
    "first_round_multiple_responses-RAGGenerator-results.jsonl"
    "first_round_multiple_responses-FourStepCoTGenerator-results.jsonl"
    "verdict_final-multiple-results-with-confidence-individual-reranked.jsonl"
)

# ==========================================
# Command-line Arguments
# ==========================================
DRY_RUN=false
SINGLE_RUN=""
SKIP_EXISTING=false
RESUME_FROM=""
TEST_CASES=0

while [[ $# -gt 0 ]]; do
    case $1 in
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        --single-run)
            SINGLE_RUN="$2"
            shift 2
            ;;
        --skip-existing)
            SKIP_EXISTING=true
            shift
            ;;
        --resume-from)
            RESUME_FROM="$2"
            shift 2
            ;;
        --test-cases)
            TEST_CASES="$2"
            shift 2
            ;;
        -h|--help)
            echo "Usage: $0 [OPTIONS]"
            echo ""
            echo "Options:"
            echo "  --dry-run              Only check directories and files, don't execute"
            echo "  --single-run N         Only run iteration N (1-5)"
            echo "  --skip-existing        Skip runs where output already exists"
            echo "  --resume-from N        Start from iteration N (skip 1 to N-1)"
            echo "  --test-cases N         Only process first N cases per JSONL (0=all, for testing)"
            echo "  -h, --help             Show this help message"
            echo ""
            echo "Note: This script only re-runs UTExecutor evaluation."
            echo "      It copies existing inference results from run_{N}/"
            echo "      and outputs to compiled_ids/run_{N}/"
            echo ""
            echo "Resource estimation:"
            echo "  Per run: 4 files × 667 instances = 2668 tests"
            echo "  Total: ~110 hours for all 5 runs (serial)"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
done

# ==========================================
# Environment Setup
# ==========================================
export PYTHONPATH="$PROJECT_ROOT/../../AssertMate:$PYTHONPATH"

# ==========================================
# Logging Setup
# ==========================================
OUTPUT_ROOT="$PROJECT_ROOT/../../runs/RQ1-replay"
mkdir -p "$OUTPUT_ROOT"
LOG_FILE="$OUTPUT_ROOT/rerun_csr_list_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=================================================="
echo "▶️  Starting serial pipeline with CSR list tracking"
echo "=================================================="
echo "Timestamp: $(date)"
echo "Project Root: $PROJECT_ROOT"
echo "UT Project Root: $UT_PROJECT_ROOT"
echo "Output directory: compiled_ids/run_N/"
echo "Log file: $LOG_FILE"
if [ "$DRY_RUN" = true ]; then
    echo "Mode: DRY RUN (no execution)"
fi
if [ "$TEST_CASES" -gt 0 ]; then
    echo "Mode: TEST MODE ($TEST_CASES cases per file)"
fi
echo "=================================================="

# ==========================================
# Helper Functions
# ==========================================
check_output_files() {
    local dir="$1"
    local required_files=(
        "first_round_multiple_responses-NaiveGenerator-results-res.json"
        "first_round_multiple_responses-RAGGenerator-results-res.json"
        "first_round_multiple_responses-FourStepCoTGenerator-results-res.json"
        "verdict_final-multiple-results-with-confidence-individual-reranked-res.json"
    )

    for file in "${required_files[@]}"; do
        if [ ! -f "$dir/$file" ]; then
            echo "❌ Missing output file: $file"
            return 1
        fi
    done
    return 0
}

# ==========================================
# Determine Run Range
# ==========================================
START_RUN=1
END_RUN=5

if [ -n "$SINGLE_RUN" ]; then
    START_RUN="$SINGLE_RUN"
    END_RUN="$SINGLE_RUN"
elif [ -n "$RESUME_FROM" ]; then
    START_RUN="$RESUME_FROM"
fi

# ==========================================
# Main Execution Loop (Serial)
# ==========================================
echo ""
echo "Starting runs $START_RUN to $END_RUN (serial execution)"

for i in $(seq $START_RUN $END_RUN); do
    echo ""
    echo "=================================================="
    echo "▶️  Run $i/5"
    echo "=================================================="

    # Define output directories under compiled_ids/
    REL_OUTPUT_DIR="compiled_ids/run_${i}"
    ABS_OUTPUT_DIR="$OUTPUT_ROOT/$REL_OUTPUT_DIR"

    echo "📁 Output directory: $ABS_OUTPUT_DIR"

    # Check if should skip
    if [ "$SKIP_EXISTING" = true ] && [ -d "$ABS_OUTPUT_DIR" ]; then
        if check_output_files "$ABS_OUTPUT_DIR"; then
            echo "⏭️  Run $i already completed, skipping"
            continue
        fi
    fi

    mkdir -p "$ABS_OUTPUT_DIR"

    # --- Step 1: Copy existing inference results ---
    echo ""
    echo "📋 Copying existing inference results from run_${i}..."

    SOURCE_DIR="$PROJECT_ROOT/../results/rq1_effectiveness/run_${i}"

    if [ ! -d "$SOURCE_DIR" ]; then
        echo "❌ Source directory not found: $SOURCE_DIR"
        exit 1
    fi

    if [ "$DRY_RUN" = false ]; then
        # Copy JSONL files (inference results)
        for file in "${UT_FILES[@]}"; do
            if [ -f "$SOURCE_DIR/$file" ]; then
                if [ "$TEST_CASES" -gt 0 ]; then
                    # Test mode: only copy first N cases
                    head -n "$TEST_CASES" "$SOURCE_DIR/$file" > "$ABS_OUTPUT_DIR/$file"
                    echo "  Copied: $file (first $TEST_CASES cases)"
                else
                    # Full mode: copy all cases
                    cp "$SOURCE_DIR/$file" "$ABS_OUTPUT_DIR/"
                    echo "  Copied: $file"
                fi
            else
                echo "❌ Source file not found: $SOURCE_DIR/$file"
                exit 1
            fi
        done
    fi

    if [ "$TEST_CASES" -gt 0 ]; then
        echo "✅ Inference results copied (TEST MODE: $TEST_CASES cases per file)"
    else
        echo "✅ Inference results copied"
    fi

    # --- Step 2: Run UTExecutor (serial) ---
    echo ""
    echo "⏳ [Step 2/2] Running UTExecutor (serial)..."

    if [ "$DRY_RUN" = false ]; then
        cd "$UT_PROJECT_ROOT"

        # Sequential processing
        for file in "${UT_FILES[@]}"; do
            echo "  Processing: $file"
            if ! "${PY:-python3}" "$SCRIPT_UT" --input_base "$ABS_OUTPUT_DIR" --files "$file" 2>&1 | tee -a "$OUTPUT_ROOT/rerun_csr_list_run_${i}.log"; then
                echo "❌ UTExecutor failed for $file in run $i"
                echo "Check log: $OUTPUT_ROOT/rerun_csr_list_run_${i}.log"
                exit 1
            fi
        done

        # Verify output
        if ! check_output_files "$ABS_OUTPUT_DIR"; then
            echo "❌ Verification failed for run $i"
            exit 1
        fi
    fi
    echo "✅ UTExecutor completed"

    echo ""
    echo "🎉 Run $i/5 completed successfully!"

done

echo ""
echo "=================================================="
echo "🎉 All runs completed successfully!"
echo "=================================================="
echo ""
echo "Output directories:"
for i in $(seq $START_RUN $END_RUN); do
    echo "  - $OUTPUT_ROOT/compiled_ids/run_${i}"
done
echo ""
echo "Log files:"
echo "  - Main: $LOG_FILE"
for i in $(seq $START_RUN $END_RUN); do
    echo "  - Run $i: $OUTPUT_ROOT/rerun_csr_list_run_${i}.log"
done
echo ""
