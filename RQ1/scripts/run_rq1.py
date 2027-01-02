"""Run RQ1 inference or Java evaluation in an isolated output directory."""
import argparse
import fcntl
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

RQ1 = Path(__file__).resolve().parents[1]
DO = RQ1.parent / "AssertMate"
UT = RQ1 / "scripts/test_execution"
EVALUATION = RQ1.parent / "datasets/human_written_prefixes/evaluation"
FRESH = RQ1.parent / "runs/RQ1"
INFERENCE = DO / "scripts/multiple_inferences"
ACTORS = [f"first_round_multiple_responses-{actor}Generator-results.jsonl"
          for actor in ("Naive", "RAG", "FourStepCoT")]
sys.path.insert(0, str(UT))
from utils.checkouts import PROJECTS

IDS = [int(line) for line in (EVALUATION / "RQ1_FM_TP_pair_ids.txt").read_text().split()]


def run(script, *params):
    subprocess.run([sys.executable, script, *map(str, params)], check=True)


def checkout(ids, create):
    if not shutil.which("defects4j"):
        raise SystemExit("Set PATH to include $D4J_HOME/framework/bin")
    selected = set(ids)
    with (EVALUATION / "defects4j_inputs.jsonl").open(encoding="utf-8") as f:
        bugs = sorted({json.loads(line)["bug_id"] for i, line in enumerate(f) if i in selected})
    for bug in bugs:
        project, version = bug.rsplit("_", 1)
        for tree, suffix in (("fixed", "f"), ("buggy", "b")):
            target = PROJECTS / bug / tree
            if create and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["defects4j", "checkout", "-p", project,
                                "-v", version + suffix, "-w", target], check=True)
            if not (target / ".defects4j.config").is_file():
                raise SystemExit(f"Expected a Defects4J checkout at {target}")
    print(f"Checked {len(bugs)} pairs of working trees in {PROJECTS}", flush=True)


def validate(path, ids, candidates=False):
    found = set()
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            key = row["id"]
            if key in found:
                raise ValueError(f"Duplicate ID {key} in {path}")
            found.add(key)
            if candidates:
                if len(row["responses"]) != 10 or len(row["probs"]) != 10:
                    raise ValueError(f"Expected ten samples and scores at {path}, ID {key}")
            elif not isinstance(row["response"], str):
                raise ValueError(f"Expected a verdict at {path}, ID {key}")
    if found != set(ids):
        raise ValueError(f"Unexpected instance IDs in {path} ({len(found)} rows, expected {len(ids)})")


def require_new(path):
    if path.exists():
        raise SystemExit(f"Refusing to overwrite {path}. Select a new --out directory.")


def process(args, ids, number):
    directory = f"run_{number}"
    out = args.out / directory
    source = RQ1 / "results/rq1_effectiveness" / directory if args.source == "saved" else out
    confidence = "" if args.no_confidence else "with-confidence-"
    verdict = f"verdict_final-multiple-results-{confidence}individual-reranked.jsonl"
    options = ["--seed", args.seed + number - 1, "--num_process", args.workers]
    print(f"[RQ1] {args.stage} run {number} -> {out}", flush=True)
    if args.stage in ("generate", "infer", "all"):
        out.mkdir(parents=True, exist_ok=False)
        run(INFERENCE / "first_round_speak_up_rerank.py", out, *options, "--limit", args.limit)
    if args.stage in ("generate", "judge", "infer", "all"):
        for name in ACTORS:
            validate(out / name, ids, candidates=True)
        if args.stage == "generate":
            return
        require_new(out / verdict)
        judge = ("judge_verdict_with_confidence.py" if args.no_confidence
                 else "judge_verdict_with_confidence_with_confidence.py")
        run(INFERENCE / judge, "--output_base", out, *options)
    expected = IDS if args.source == "saved" else ids
    validate(source / verdict, expected)
    if args.stage in ("evaluate", "all"):
        files = [verdict]
        if args.agents:
            for name in ACTORS:
                validate(source / name, expected, candidates=True)
            files += ACTORS
        with (PROJECTS / ".assertmate.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for name in files:
                require_new(out / (Path(name).stem + "-res.json"))
            run(UT / "utils/UTExecutor.py", "--input_base", source, "--output_base", out,
                "--limit", args.limit, "--files", *files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["checkout", "generate", "judge", "infer", "evaluate", "all"])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--runs", nargs="+", type=int, default=[1, 2, 3, 4, 5])
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--seed", type=int, default=888)
    parser.add_argument("--limit", type=int, default=0, help="First N instances, 0 for the whole dataset")
    parser.add_argument("--source", choices=["fresh", "saved"], default="fresh")
    parser.add_argument("--agents", action="store_true", help="Evaluate individual agents as well")
    parser.add_argument("--no-confidence", action="store_true", help="Run the alternative Judge")
    args = parser.parse_args()
    if args.source == "saved" and args.stage != "evaluate":
        parser.error("--source saved is for evaluate only")
    if min(args.runs) < 1 or len(args.runs) != len(set(args.runs)):
        parser.error("--runs requires distinct positive integers")
    if args.workers < 1 or not 0 <= args.limit <= len(IDS):
        parser.error(f"Use a positive worker count and --limit between 0 and {len(IDS)}")
    args.out = (args.out or (FRESH if args.source == "fresh" else FRESH.parent / "RQ1-replay")).resolve()
    if args.out.is_relative_to(RQ1.parent) and not args.out.is_relative_to(RQ1.parent / "runs"):
        parser.error("Choose an output directory under runs/ or outside the repository")
    ids = IDS[:args.limit or None]
    if args.stage in ("checkout", "evaluate", "all"):
        checkout(ids, args.stage == "checkout")
    if args.stage != "checkout":
        for number in args.runs:
            process(args, ids, number)


if __name__ == "__main__":
    main()
