#!/usr/bin/env python3
"""Re-evaluate a baseline over Defects4J and save per-instance outcomes.

Why this exists
---------------
The five-run baseline ``-res.json`` files store only aggregate id lists.  They
do not store which candidate *compiled*, so a bug-level CSR cannot be
reconstructed from them.  This script re-runs the fixed-version evaluation
(``cal_pass_rate``) and, optionally, the buggy-version detection
(``bug_detect``) for every candidate, and writes one JSON record per
candidate:

    {"id": ..., "bug": ..., "compiled": 1/0, "passed": 1/0,
     "buggy_failed": 1/0, "elapsed_fixed": ..., "elapsed_buggy": ...,
     "error": null}

Safety / concurrency
--------------------
Defects4J mutates a project's test file in ``<bug>/fixed`` or ``<bug>/buggy``
and restores it in a ``finally`` block.  Two evaluations of the *same bug*
must never run concurrently.  This script therefore makes one task per bug
and runs the bug's candidates sequentially inside that task.  Different bugs
use different project directories, so ``--workers`` processes are safe.

Run from the repository root, for example:
    python3 RQ1/scripts/analysis/rerun_baseline_per_instance.py --method EditAS --check-inputs
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import sys
import time
import traceback
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List

# ---------------------------------------------------------------------------
# Toolchain (project-scoped; does not modify the system)
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[3]
UT_ROOT = str(ROOT / "RQ1/scripts/test_execution")
sys.path.insert(0, UT_ROOT)

from utils.checkouts import PROJECTS
from loguru import logger  # noqa: E402

# ---------------------------------------------------------------------------
# Method definitions
# ---------------------------------------------------------------------------

EVALUATION = ROOT / "datasets/human_written_prefixes/evaluation"
BASELINE_DIR = os.path.join(EVALUATION, "baseline")
ABLATION_DIR = os.path.join(EVALUATION, "ablation")
REPO_BASELINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../results/baseline'))

METHODS = {
    # NOTE: results/rq1_effectiveness/baseline_summaries/ChatAssert-res*.json were produced from
    # BaselineRAGGenerator (Qwen32B), as recorded in their "group" field.
    # The true ChatAssert generation is kept as "ChatAssert-proper".
    "ChatAssert": {
        "instances": os.path.join(
            ABLATION_DIR,
            "first_round_speak_up-BaselineRAGGenerator-results_Qwen32B.jsonl",
        ),
        "kind": "jsonl",
        "responses": None,
    },
    "ChatAssert-proper": {
        "instances": os.path.join(
            REPO_BASELINE_DIR, "first_round_speak_up-ChatAssert-results.jsonl"
        ),
        "kind": "jsonl",
        "responses": None,
    },
    "RetriGen": {
        "instances": None,
        "kind": "pkl",
        "responses": os.path.join(
            BASELINE_DIR, "RetriGen-Defects4J-RQ1-outputs.jsonl"
        ),
    },
    "EditAS": {
        "instances": None,
        "kind": "pkl",
        "responses": os.path.join(BASELINE_DIR, "EditAS-Defects4J-1-outputs.json"),
    },
    "TOGLL": {
        "instances": None,
        "kind": "pkl",
        "responses": os.path.join(BASELINE_DIR, "result.text"),
    },
    "TOGLL-datanew": {
        "instances": None,
        "kind": "pkl",
        "responses": os.path.join(BASELINE_DIR, "result_togll_datanew.txt"),
    },
}

# Bugs that the evaluators subtract from the denominator.  They are irrelevant
# for RQ1 and are skipped here.
EXCLUDED_BUGS = {
    "Mockito_18", "Mockito_1", "Mockito_22", "Math_100", "Mockito_24",
}

# Globals inherited by forked workers.
EVAL = None
INSTANCES: List = []
BUG_IDS: Dict[str, List[int]] = {}
RUN_BUGGY = True
MODEL_BUG_OF: List[str] = []


def _load_instances(method: str, predictions: str) -> List:
    spec = METHODS[method]
    if spec["kind"] == "jsonl":
        with open(predictions, "r", encoding="utf-8") as reader:
            return [json.loads(line) for line in reader if line.strip()]

    # RetriGen / EditAS / TOGLL use the shared input_instances pickle.
    import pickle
    with open(os.path.join(BASELINE_DIR, "data.pkl"), "rb") as reader:
        input_instances = pickle.load(reader)
    response_dict = _load_responses(method, predictions)
    if set(response_dict) != {t_group[0].id for _, t_group in input_instances}:
        raise ValueError(f"{predictions}: prediction IDs do not match the RQ1 pairs")
    instances = []
    for _, t_group in input_instances:
        instance = t_group[0]
        instances.append({
            "id": instance.id,
            "focal_method": instance.focal_method,
            "test_prefix": instance.test_prefix,
            "expected_value": instance.expected_value,
            "response": response_dict[instance.id],
        })
    return instances


def _load_responses(method: str, path: str) -> Dict[int, str]:
    out: Dict[int, str] = {}
    field = {"RetriGen": "prediction", "EditAS": "result"}.get(method, "response")
    with open(path, "r", encoding="utf-8") as reader:
        records = json.load(reader) if method == "EditAS" else (json.loads(line) for line in reader if line.strip())
        for obj in records:
            pair_id = int(obj["id"])
            if pair_id in out or not isinstance(obj[field], str) or not obj[field].strip():
                raise ValueError(f"{path}: duplicate or invalid prediction for pair {pair_id}")
            assertion = obj[field].strip()
            if method in {"EditAS", "RetriGen"} and not assertion.endswith(";"):
                assertion += ";"
            out[pair_id] = "```\n" + assertion + "\n```\n"
    return out


def _instance_id(instance) -> int:
    return int(instance["id"])


def _instance_bug(instance_id: int) -> str:
    return MODEL_BUG_OF[instance_id]


def _eval_one(index: int) -> dict:
    instance = INSTANCES[index]
    instance_id = _instance_id(instance)
    bug = _instance_bug(instance_id)
    record = {
        "id": instance_id,
        "bug": bug,
        "compiled": None,
        "passed": None,
        "buggy_failed": None,
        "elapsed_fixed": None,
        "elapsed_buggy": None,
        "error": None,
    }
    try:
        start = time.time()
        fixed = EVAL.cal_pass_rate([instance])
        record["elapsed_fixed"] = time.time() - start
        record["compiled"] = int(round(float(fixed["compile_rate"])))
        record["passed"] = int(instance_id in set(fixed["passed-ids"]))
    except Exception:
        record["error"] = "fixed: " + traceback.format_exc(limit=3)

    if RUN_BUGGY:
        try:
            start = time.time()
            failed = EVAL.bug_detect([instance])
            record["elapsed_buggy"] = time.time() - start
            record["buggy_failed"] = int(instance_id in set(failed))
        except Exception:
            record["error"] = (record["error"] or "") + "\nbuggy: " + \
                traceback.format_exc(limit=3)
    return record


def _eval_bug(bug: str) -> List[dict]:
    out = []
    for index in BUG_IDS[bug]:
        out.append(_eval_one(index))
    return out


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", required=True, choices=sorted(METHODS))
    parser.add_argument("--predictions", help="Path to the method's saved predictions")
    parser.add_argument("--check-inputs", action="store_true", help="Verify the prediction IDs without running Java")
    parser.add_argument(
        "--output",
        default=None,
        help="Output JSONL (default: runs/RQ1/baseline_per_instance/<method>.jsonl)",
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--limit-bugs", type=int, default=0,
        help="Only evaluate the first N bugs (pilot).",
    )
    parser.add_argument(
        "--bugs", default=None,
        help="Comma-separated bug ids to evaluate (overrides --limit-bugs).",
    )
    parser.add_argument(
        "--no-buggy", action="store_true",
        help="Skip buggy-version detection (fixed-version compile/pass only).",
    )
    parser.add_argument(
        "--skip-existing", action="store_true",
        help="Resume: skip ids already present in --output.",
    )
    parser.add_argument(
        "--log-level", default="WARNING",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return parser.parse_args()


def init_worker(method, predictions, run_buggy, bug_ids, level):
    global EVAL, INSTANCES, BUG_IDS, RUN_BUGGY, MODEL_BUG_OF
    logger.remove()
    logger.add(sys.stderr, level=level)
    from utils import UTExecutor as EVAL
    INSTANCES = _load_instances(method, predictions)
    RUN_BUGGY = run_buggy
    MODEL_BUG_OF = [obj["bug_id"] for obj in EVAL.comparison_group]
    BUG_IDS = bug_ids


def main() -> None:
    args = parse_args()
    spec = METHODS[args.method]
    predictions = args.predictions or spec["instances"] or spec["responses"]
    if args.method == "EditAS" and not args.predictions and not os.path.exists(predictions):
        predictions = str(ROOT / "RQ1/results/baseline_predictions/EditAS-Defects4J-1-outputs.json")
    if args.method == "ChatAssert-proper" and not args.predictions and not os.path.exists(predictions):
        predictions = os.path.join(BASELINE_DIR, "first_round_speak_up-ChatAssert-results.jsonl")
    predictions = str(Path(predictions).expanduser().resolve())
    init_worker(args.method, predictions, not args.no_buggy, {}, args.log_level)
    expected = set(map(int, (EVALUATION / "RQ1_FM_TP_pair_ids.txt").read_text().split()))
    ids = {_instance_id(instance) for instance in INSTANCES}
    if len(INSTANCES) != len(ids) or ids != expected:
        raise ValueError("Expected a unique instance for every RQ1 pair")
    print(f"{args.method}: {len(ids)} predictions from {predictions}")
    if args.check_inputs:
        return

    for name, subdir in (("D4J_HOME", "framework/bin"), ("JAVA_HOME", "bin")):
        if os.getenv(name):
            os.environ["PATH"] = str(Path(os.environ[name]).resolve() / subdir) + os.pathsep + os.environ["PATH"]
    if not shutil.which("defects4j"):
        raise SystemExit("Set D4J_HOME or add defects4j to PATH")
    if not PROJECTS.is_dir():
        raise SystemExit(f"Expected Defects4J checkouts under {PROJECTS}")
    output = Path(args.output or ROOT / "runs/RQ1/baseline_per_instance" / f"{args.method}.jsonl").resolve()
    with (PROJECTS / ".assertmate.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        evaluate(args, predictions, output)


def evaluate(args, predictions, output):
    # Group candidate indices by bug.  Instances for excluded bugs are dropped.
    by_bug: Dict[str, List[int]] = defaultdict(list)
    for index, instance in enumerate(INSTANCES):
        instance_id = _instance_id(instance)
        bug = MODEL_BUG_OF[instance_id]
        if bug not in EXCLUDED_BUGS:
            by_bug[bug].append(index)

    if args.bugs:
        wanted = {b.strip() for b in args.bugs.split(",") if b.strip()}
        by_bug = {b: v for b, v in by_bug.items() if b in wanted}
    if args.limit_bugs:
        keep = sorted(by_bug)[: args.limit_bugs]
        by_bug = {b: by_bug[b] for b in keep}

    if not by_bug:
        raise ValueError("No RQ1 pairs selected")
    existing_ids = set()
    if args.skip_existing and os.path.exists(output):
        with open(output, "r", encoding="utf-8") as reader:
            for line in reader:
                line = line.strip()
                if line:
                    record = json.loads(line)
                    if record.get("error") or record["id"] in existing_ids or (record["buggy_failed"] is None) != args.no_buggy:
                        raise ValueError(f"Incompatible record in {output}, specify another --output")
                    existing_ids.add(record["id"])
        by_bug = {
            bug: [i for i in indices if _instance_id(INSTANCES[i]) not in existing_ids]
            for bug, indices in by_bug.items()
        }
        by_bug = {b: v for b, v in by_bug.items() if v}

    for bug in by_bug:
        for version in (("fixed",) if args.no_buggy else ("fixed", "buggy")):
            checkout = PROJECTS / bug / version
            if not (checkout / ".defects4j.config").is_file():
                raise FileNotFoundError(f"Expected a Defects4J checkout at {checkout}")
    output.parent.mkdir(parents=True, exist_ok=True)
    total = sum(len(v) for v in by_bug.values())
    print(
        f"method={args.method} bugs={len(by_bug)} instances={total} "
        f"workers={args.workers} buggy={RUN_BUGGY} output={output}",
        flush=True,
    )

    mode = "a" if args.skip_existing and os.path.exists(output) else "x"
    started = time.time()
    done = 0
    failed = 0
    with open(output, mode, encoding="utf-8") as writer, \
            ProcessPoolExecutor(
                max_workers=args.workers, initializer=init_worker,
                initargs=(args.method, predictions, RUN_BUGGY, dict(by_bug), args.log_level)
            ) as pool:
        futures = {pool.submit(_eval_bug, bug): bug for bug in sorted(by_bug)}
        for future in as_completed(futures):
            bug = futures[future]
            try:
                records = future.result()
            except Exception:
                failed += 1
                print(f"[FAIL] {bug}: {traceback.format_exc(limit=2)}",
                      flush=True)
                continue
            for record in records:
                writer.write(json.dumps(record, ensure_ascii=False) + "\n")
                done += 1
                if record["error"]:
                    failed += 1
            writer.flush()
            elapsed = time.time() - started
            rate = done / elapsed if elapsed else 0.0
            print(
                f"[{done}/{total}] bug={bug} n={len(records)} "
                f"elapsed={elapsed / 60:.1f}m rate={rate:.2f} inst/s",
                flush=True,
            )

    print(
        f"Done: {done} instances, {failed} errors, "
        f"{(time.time() - started) / 60:.1f} min -> {output}"
    )
    if failed or done != total:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
