# AssertMate

Replication package for *Agent-Based Test Assertion Generation via Diverse Perspective Aggregation*.

[AssertMate/](AssertMate/) contains the shared implementation of the actual value constructor (ActVCon), the expected value generator (EVGen), and the Judge. The [prompt templates](https://github.com/LeonYang95/AssertMate/tree/main/assets) cover CGA, RAGA, CoTA, and the Judge.

| Experiment | Inputs | What to reproduce |
| --- | --- | --- |
| [RQ1 — Effectiveness comparison](RQ1/README.md) | Human-written test prefixes | Compare AssertMate with EditAS, TOGLL, RetriGen, and ChatAssert\*. |
| [RQ2 — Integration with EvoSuite](RQ2/README.md) | EvoSuite-generated test prefixes | Evaluate generated assertions against real bugs and mutants. |
| [RQ3 — Ablation study](RQ3/README.md) | Human-written test prefixes and RQ1 predictions | Compare individual agents, Voting, Debate, and the Judge. |
| [Supplementary analyses](supplementary_analysis/README.md) | Human-written test prefixes and saved executions | Check bug-level sensitivity, probability-based reranking, and single-perspective variants. |

Each RQ has a script guide in its README, runnable code in `scripts/`, and saved predictions and reports in `results/`. Run commands from the repository root.

## Prepare the data and reproduce saved results

Use Linux with Python 3.10–3.12, Bash, GNU coreutils, tar, and xz. The following commands need only the Python standard library and the bundled data.

```bash
bash unpack_inputs.sh
python3 RQ1/scripts/summarize_results.py --baselines
python3 RQ2/scripts/run_rq2.py stats
python3 RQ3/scripts/compare.py
```

[unpack_inputs.sh](unpack_inputs.sh) restores the inputs, predictions, and execution reports. Each result archive extracts into a folder of the same name beside the archive. Each input pairs a focal method (FM) with a test prefix (TP).

| Prepared dataset | Used by | Construction scripts |
| --- | --- | --- |
| [667 human-written FM–TP pairs](datasets/human_written_prefixes/) | RQ1 and RQ3 | [RQ1 data preparation](RQ1/scripts/data_preparation/) |
| [2,203 EvoSuite-generated FM–TP pairs](datasets/evosuite_prefixes/) | RQ2 | [RQ2 data preparation](RQ2/scripts/data_preparation/) |

## Set up new runs

Install the Python dependencies for inference, test execution, and additional statistical analyses.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### Defects4J

To execute Java tests, install JDK 8, Git, Subversion, Perl 5, and cpanminus. Set `JAVA_HOME` to your JDK directory and use a dedicated writable directory for the project checkouts. Initialize [Defects4J v2.1.0](https://github.com/rjust/defects4j/tree/v2.1.0) once.

```bash
export JAVA_HOME=/path/to/jdk8
export D4J_HOME="$HOME/tools/defects4j-2.1.0"
export D4J_PROJECTS="$HOME/work/defects4j-projects"
export PATH="$JAVA_HOME/bin:$D4J_HOME/framework/bin:$PATH"
export TZ=America/Los_Angeles

git clone --branch v2.1.0 --single-branch https://github.com/rjust/defects4j.git "$D4J_HOME"
(cd "$D4J_HOME" && cpanm --installdeps . && ./init.sh)
defects4j info -p Lang
```

If you install Perl modules locally, include their `lib/perl5` directory in `PERL5LIB`. RQ1 and RQ3 share fixed and buggy checkouts under `D4J_PROJECTS`. RQ2 uses the bundled EvoSuite 1.1.0 JAR. The [single-perspective experiment](supplementary_analysis/README.md) checks for a separate Defects4J v2.0.1 installation.

### Model configuration

For new predictions, serve DeepSeek-Coder-7B-Instruct on an OpenAI-compatible endpoint with chat and text completions, multiple candidates, token log probabilities, and sampling seeds. Use the server's model ID and a matching local tokenizer with its chat template.

```bash
export ASSERTMATE_BASE_URL=http://127.0.0.1:8000/v1
export ASSERTMATE_MODEL=deepseek-coder-7b-instruct
export ASSERTMATE_TOKENIZER=/path/to/tokenizer
export ASSERTMATE_API_KEY=EMPTY
```

Replace `EMPTY` if your server requires authentication. Follow each experiment's guide to generate new predictions under `runs/` or to evaluate saved predictions without a model server.
