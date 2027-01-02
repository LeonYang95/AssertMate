# Supplementary analyses

Follow the [setup guide](../README.md) and run all commands from the repository root.
Unpack the data once before running the analyses.

```bash
bash unpack_inputs.sh
```

## RQ1 — Bug-level sensitivity analysis

Reproduce the saved [CSV](rq1_bug_level_sensitivity/results/cliffs_delta/cliffs_delta.csv).

```bash
python3 supplementary_analysis/rq1_bug_level_sensitivity/scripts/cliffs_delta.py
```

Add `--all-comparisons` to include additional comparisons in the CSV.

Run the optional sensitivity checks on the saved summaries and baseline reruns.

```bash
python3 supplementary_analysis/rq1_bug_level_sensitivity/scripts/bug_level_sensitivity.py
python3 supplementary_analysis/rq1_bug_level_sensitivity/scripts/bug_level_sensitivity_rerun.py
```

## RQ3 — Probability-based reranking

Summarize the saved reranking results and compare sampling runs.

```bash
python3 supplementary_analysis/rq3_probability_based_reranking/scripts/summarize_reranking.py
python3 supplementary_analysis/rq3_probability_based_reranking/scripts/compare_sampling_runs.py
```

To reevaluate the saved candidates, set up Defects4J and run the following commands.

```bash
python3 RQ1/scripts/run_rq1.py checkout
bash supplementary_analysis/rq3_probability_based_reranking/scripts/run_probability_based_reranking.sh
python3 supplementary_analysis/rq3_probability_based_reranking/scripts/summarize_reranking.py \
  --input-dir runs/supplementary_analysis/rq3_probability_based_reranking/candidates \
  --csv runs/supplementary_analysis/rq3_probability_based_reranking/reevaluated.csv
```

## RQ3 — Single-perspective variants

Configure the model and tokenizer, set `JAVA_HOME` to JDK 8 and initialize a separate Defects4J v2.0.1 checkout once.

```bash
export R18_D4J="$HOME/tools/defects4j-2.0.1"
git clone --branch v2.0.1 --single-branch https://github.com/rjust/defects4j.git "$R18_D4J"
(cd "$R18_D4J" && cpanm --installdeps . && ./init.sh)
```

Run the variants, summarize their results and use the `Judge` row from `compare.py` for AssertMate.

```bash
python3 supplementary_analysis/rq3_single_perspective_variants/scripts/run_single_perspective_variants.py --work-dir /tmp
python3 supplementary_analysis/rq3_single_perspective_variants/scripts/summarize_single_perspective_variants.py \
  --csv runs/supplementary_analysis/rq3_single_perspective_variants/metrics.csv
python3 RQ3/scripts/compare.py --judge main
```

For a quick inference check, add `--smoke --inference-only` to `run_single_perspective_variants.py`.
