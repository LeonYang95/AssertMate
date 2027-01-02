"""Generate RQ3 predictions or evaluate predictions with Defects4J."""

import argparse
import fcntl
import json
import os
import shlex
import shutil
from tempfile import NamedTemporaryFile
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from rq3_data import (
    AGENTS, ORACLE, ROOT, RUNS, STEMS, UT, ensure_output, populations, read_result, run_dir,
)

sys.path.insert(0, str(ROOT))
from AssertMate.data.defects4j import restore_prediction

SCRIPTS = Path(__file__).resolve().parent
CANDIDATES = [f"first_round_multiple_responses-{name}-results.jsonl" for name in AGENTS.values()]


def check_predictions(path, method, expected, allow_full=False):
    fields = {"id", "test_prefix", "focal_method"}
    if method in AGENTS:
        fields.add("history")
    elif method == "candidates":
        fields.update(("responses", "probs", "history"))
    else:
        fields.add("unanimous_conclusion" if method == "Debate" else "response")
    ids = set()
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            obj = json.loads(line)
            absent = fields - obj.keys()
            if absent:
                raise ValueError(f"{path}:{line_no}: expected {sorted(absent)}")
            obj = restore_prediction(obj)
            if obj["id"] in ids:
                raise ValueError(f"{path}:{line_no}: duplicate ID {obj['id']}")
            if method in AGENTS and (not obj["history"] or "content" not in obj["history"][-1]):
                raise ValueError(f"{path}:{line_no}: expected final history content")
            if method == "candidates" and (len(obj["responses"]) != 10 or len(obj["probs"]) != 10):
                raise ValueError(f"{path}:{line_no}: invalid responses/probs")
            ids.add(obj["id"])
    if ids != expected and not (allow_full and ids == populations()[0]):
        raise ValueError(f"{path}: expected {len(expected)} RQ1 FM–TP IDs, read {len(ids)} distinct IDs")


def execute(args, script, *params):
    command = [os.environ.get("PY", sys.executable), str(script), *map(str, params)]
    print(shlex.join(command), flush=True)
    if not args.dry_run:
        subprocess.run(command, cwd=ROOT, check=True)


def infer(args, n, out):
    rq1 = args.rq1_root / f"run_{n}"
    sampling = ["--seed", args.seed + n - 1, "--temperature", args.temperature, "--limit", args.limit]
    if args.part != "actors":
        for filename in CANDIDATES:
            check_predictions(rq1 / filename, "candidates", args.ids, allow_full=True)
        check_predictions(rq1 / (STEMS["Judge"] + ".jsonl"), "Judge", args.ids, allow_full=True)

    def generate(methods, script, *params):
        targets = {m: out / (STEMS[m] + ".jsonl") for m in methods}
        if any(path.exists() for path in targets.values()):
            if not args.resume:
                raise ValueError(f"Predictions already exist in {out}. Select a new --out or use --resume")
        else:
            execute(args, SCRIPTS / script, "--output_base", out, *params)
            if args.dry_run:
                return
        for name, path in targets.items():
            check_predictions(path, name, args.ids)

    if args.part != "consensus":
        generate(AGENTS, "first_round_speak_up_temp.py", "--num_process", args.processes, *sampling)
    else:
        for agent in AGENTS:
            check_predictions(out / (STEMS[agent] + ".jsonl"), agent, args.ids)
    if args.part != "actors":
        generate(["Voting"], "vote_from_speak_up.py")
        generate(["Debate"], "debate_with_confidence.py", "--input_base", rq1,
                 "--num_process", args.workers, *sampling)
        copy_prediction(args, rq1 / (STEMS["Judge"] + ".jsonl"), out)


def copy_prediction(args, src, out):
    dst = ensure_output(out / src.name)
    if dst.exists() and not args.resume:
        raise ValueError(f"Prediction exists at {dst}. Choose a new --out or use --resume")

    def selected_lines():
        with src.open("rb") as stream:
            for line in stream:
                if not args.limit or json.loads(line)["id"] in args.ids:
                    yield line

    if dst.exists():
        with dst.open("rb") as stream:
            if any(stream.readline() != line for line in selected_lines()) or stream.read(1):
                raise ValueError(f"Conflicting prediction in {dst}")
    elif not args.dry_run:
        with NamedTemporaryFile(dir=out, delete=False) as tmp:
            tmp.writelines(selected_lines())
        Path(tmp.name).replace(dst)


@contextmanager
def checkout_lock(ids):
    d4j = os.environ.get("D4J_HOME")
    default = Path(d4j) / "d4j_projects" if d4j else ROOT / "runs/d4j_projects"
    checkouts = Path(os.environ.get("D4J_PROJECTS", default)).resolve()
    os.environ["D4J_PROJECTS"] = str(checkouts)
    if d4j:
        os.environ["D4J_HOME"] = str(Path(d4j).resolve())
        os.environ["PATH"] = f"{os.environ['D4J_HOME']}/framework/bin:" + os.environ["PATH"]
    if os.environ.get("JAVA_HOME"):
        os.environ["PATH"] = f"{os.environ['JAVA_HOME']}/bin:" + os.environ["PATH"]
    if not checkouts.is_dir() or not shutil.which("defects4j"):
        raise ValueError("Check D4J_PROJECTS and the defects4j executable in D4J_HOME/framework/bin or PATH")
    mapping = populations()[3]
    for bug in {mapping[i] for i in ids}:
        for version in ("fixed", "buggy"):
            checkout = checkouts / bug / version
            if not (checkout / ".defects4j.config").is_file():
                raise ValueError(f"Expected Defects4J checkout at {checkout}")
    with (checkouts / ".assertmate.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def evaluate(args, n, out):
    for method, stem in STEMS.items():
        if args.part == "actors" and method not in AGENTS:
            continue
        if args.part == "consensus" and method in AGENTS:
            continue
        src = (run_dir(method, n) if args.source == "saved" else out) / (stem + ".jsonl")
        check_predictions(src, method, args.ids, allow_full=args.source == "saved")
        if args.source == "saved":
            copy_prediction(args, src, out)
        result = ensure_output(out / (stem + "-res.json"))
        if result.exists():
            if not args.resume:
                raise ValueError(f"{result} exists. Choose a new --out or use --resume")
        elif method in AGENTS or method == "Judge":
            execute(args, UT / "utils/UTExecutor.py", "--input_base", out, "--files", src.name)
        else:
            execute(args, SCRIPTS / "multiple_evaluate/run_ut_file_parallel.py",
                    "--input_base", out, "--file", src.name, "--workers", args.workers)
        if result.exists() or not args.dry_run:
            read_result(result, selected=args.ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("infer", "evaluate"))
    parser.add_argument("--source", choices=("saved", "fresh"), help="Prediction source for evaluate")
    parser.add_argument("--out", type=Path, default=ROOT / "runs/RQ3")
    parser.add_argument("--rq1-root", type=Path, default=ROOT / "runs/RQ1",
                        help="Directory holding run_N for debate candidates and Judge predictions")
    parser.add_argument("--part", choices=("all", "actors", "consensus"), default="all")
    parser.add_argument("--runs", type=int, choices=RUNS, nargs="+", default=RUNS)
    parser.add_argument("--processes", type=int, default=10, help="Single-agent inference processes")
    parser.add_argument("--workers", type=int, default=16, help="Debate / parallel Defects4J workers")
    parser.add_argument("--temperature", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=888, help="Seed for run 1")
    parser.add_argument("--limit", type=int, default=0, help="Use the first N RQ1 IDs, 0 for all")
    parser.add_argument("--resume", action="store_true", help="Validate completed files before reusing them")
    parser.add_argument("--dry-run", action="store_true", help="Check inputs and print commands without writing")
    args = parser.parse_args()
    if (args.stage == "evaluate") != bool(args.source):
        parser.error("Use --source saved or --source fresh only with evaluate")
    if args.workers < 1 or args.processes < 1 or len(set(args.runs)) != len(args.runs):
        parser.error("Choose positive worker counts and distinct runs")
    if not 0 <= args.limit <= 667:
        parser.error("Choose a limit between 0 and 667")
    args.ids = set(sorted(populations()[0])[:args.limit or None])
    args.rq1_root = args.rq1_root.resolve()
    os.environ["PYTHONPATH"] = os.pathsep.join([str(ORACLE), str(UT), os.environ.get("PYTHONPATH", "")])
    try:
        for n in args.runs:
            out = ensure_output(args.out / f"run_{n}")
            print(f"Run {n} -> {out}", flush=True)
            if not args.dry_run:
                out.mkdir(parents=True, exist_ok=True)
            if args.stage == "infer":
                infer(args, n, out)
            elif args.dry_run:
                evaluate(args, n, out)
            else:
                with checkout_lock(args.ids):
                    evaluate(args, n, out)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
