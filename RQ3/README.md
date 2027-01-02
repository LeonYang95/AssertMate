# RQ3 — Ablation study

Run the commands from the repository root. See the [setup guide](../README.md) for dependencies, Defects4J and model configuration.

## Compare saved results

```bash
bash unpack_inputs.sh
python3 RQ3/scripts/compare.py
python3 RQ3/scripts/vote_from_speak_up.py --verify
```

`compare.py` compares CGA, RAGA, CoTA, Voting, Debate and the Judge. Add `--json` for JSON output or `--judge main` to use the main RQ1 Judge reports.

## Reevaluate saved predictions

Set up Defects4J and run `checkout` once before evaluating predictions.

```bash
python3 RQ1/scripts/run_rq1.py checkout
python3 RQ3/scripts/run_rq3.py evaluate --source saved --out runs/RQ3-replay
python3 RQ3/scripts/compare.py --results runs/RQ3-replay
```

Add `--dry-run` to the evaluation command to check the inputs and preview the commands.

## Generate and evaluate new predictions

After checkout, configure the model. These commands reuse the saved RQ1 candidates and Judge predictions.

```bash
python3 RQ3/scripts/run_rq3.py infer --rq1-root RQ1/results/rq1_effectiveness
python3 RQ3/scripts/run_rq3.py evaluate --source fresh
python3 RQ3/scripts/compare.py --results runs/RQ3
```

To regenerate the RQ1 predictions, run `python3 RQ1/scripts/run_rq1.py infer` first and omit `--rq1-root RQ1/results/rq1_effectiveness`.

## Analyze Judge overrides and agent overlap

```bash
python3 RQ3/scripts/judge_overrides.py --run 1
python3 RQ3/scripts/judge_overrides_multi_run.py
python3 RQ3/scripts/judge_random_baseline.py --run 1
python3 RQ3/scripts/agent_overlap.py --run 1
```

Add `--results runs/RQ3` to any of these commands to analyze a new evaluation.

## Script guide

| Script | Purpose |
| --- | --- |
| [first_round_speak_up_temp.py](scripts/first_round_speak_up_temp.py) | Generates each agent’s predictions. |
| [vote_from_speak_up.py](scripts/vote_from_speak_up.py) | Generates voting predictions or checks saved votes with `--verify`. |
| [debate_with_confidence.py](scripts/debate_with_confidence.py) | Runs Debate on the RQ1 candidates. |
| [run_ut_file_parallel.py](scripts/multiple_evaluate/run_ut_file_parallel.py) | Evaluates Voting and Debate predictions. |
| [judge_overrides.py](scripts/judge_overrides.py) | Compares the Judge with CoTA for one run. |
| [judge_overrides_multi_run.py](scripts/judge_overrides_multi_run.py) | Summarizes Judge overrides across runs. |
| [judge_random_baseline.py](scripts/judge_random_baseline.py) | Compares the Judge with random selection. |
| [agent_overlap.py](scripts/agent_overlap.py) | Saves overlap plots to `runs/RQ3/figs/run_N/`. |
