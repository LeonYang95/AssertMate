# RQ1 — Effectiveness comparison

Run the commands from the repository root. See the [setup guide](../README.md) for dependencies, Defects4J and model configuration.

## Compare saved results

```bash
bash unpack_inputs.sh
python3 RQ1/scripts/summarize_results.py --baselines
python3 RQ1/scripts/summarize_results.py --csr-list --agents
```

Use `--baselines` to compare AssertMate with [EditAS](https://github.com/swf-cqu/EditAS), [TOGLL](https://doi.org/10.6084/m9.figshare.28282721), [RetriGen](https://github.com/iSEngLab/RetriGen) and [ChatAssert](https://github.com/ncsu-swat/chatassert).
Use `--csr-list --agents` to compare the Judge with CGA, RAGA and CoTA.

## Reevaluate saved predictions

Set up Defects4J and run `checkout` once before evaluating predictions.

```bash
python3 RQ1/scripts/run_rq1.py checkout
python3 RQ1/scripts/run_rq1.py evaluate --source saved --agents
python3 RQ1/scripts/summarize_results.py --results runs/RQ1-replay --agents
```

## Generate and evaluate new predictions

After checkout, configure the model and run the following commands.

```bash
python3 RQ1/scripts/run_rq1.py infer
python3 RQ1/scripts/run_rq1.py evaluate --agents
python3 RQ1/scripts/summarize_results.py --results runs/RQ1 --agents
```

For a quick test, run `python3 RQ1/scripts/run_rq1.py all --runs 1 --limit 2 --out runs/RQ1-smoke`.

## Analyze baselines

Use `summarize_test_groups.py` to compare test groups and `paired_significance_tests.py` to compare methods for a selected run.

```bash
python3 RQ1/scripts/summarize_test_groups.py --group_by fm_tp
python3 RQ1/scripts/paired_significance_tests.py --run 1
```

To evaluate your own predictions after checkout, replace the example path with your prediction file.

```bash
python3 RQ1/scripts/analysis/rerun_baseline_per_instance.py --method EditAS --predictions /path/to/predictions.json
```

Add `--check-inputs` to validate the file without running Java.

## Script guide

| Script | Purpose |
| --- | --- |
| [map_focal_methods.py](scripts/data_preparation/map_focal_methods.py) | Maps triggering tests to focal methods. |
| [collect_unit_tests.py](scripts/data_preparation/collect_unit_tests.py) | Extracts unit tests from fixed revisions. |
| [retrieve_examples.py](scripts/data_preparation/retrieve_examples.py) | Retrieves a similar test for each input. |
| [first_round_speak_up_rerank.py](../AssertMate/scripts/multiple_inferences/first_round_speak_up_rerank.py) | Generates and scores candidate assertions. |
| [judge_verdict_with_confidence_with_confidence.py](../AssertMate/scripts/multiple_inferences/judge_verdict_with_confidence_with_confidence.py) | Selects the final assertion. |
| [UTExecutor.py](scripts/test_execution/utils/UTExecutor.py) | Runs tests on fixed and buggy revisions. |
