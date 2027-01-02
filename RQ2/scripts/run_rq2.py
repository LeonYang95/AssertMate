"""Run the RQ2 pipeline from the repository root, one stage at a time."""

import argparse
import csv
import json
import os
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

RQ2 = Path(__file__).resolve().parents[1]
ROOT = RQ2.parent
DO = ROOT / "AssertMate"
INTEGRATION = RQ2 / "scripts/evosuite_integration"
SCRIPTS = INTEGRATION / "scripts"
SAVED = RQ2 / "results/rq2_evosuite_baselines"
REPEATS = RQ2 / "results/repeated_runs"
PROJECTS = "Cli Closure Codec Collections Compress Csv Jsoup Lang Math Mockito Time".split()
VERDICT = "verdict_final-multiple-results-with-confidence-individual-reranked.jsonl"
BASELINES = {
    "editas": ("editas_integrated", "EditAS-Defects4J-2-outputs.json"),
    "retrigen": ("retrigen_integrated", "RetriGen-Defects4J-RQ2-outputs.jsonl"),
    "togll": ("togll_integrated", "togll.jsonl"),
    "togll-dn": ("togll_data_new_integrated", "togll_datanew.jsonl"),
    "chatassert": ("chatassert_integrated", "first_round_speak_up-BaselineRAGGenerator-results.jsonl"),
    "chatassert-dc7b": ("chatassert_dc_7b_integrated", "first_round_speak_up-BaselineRAGGenerator-results_DC-7B.jsonl"),
    "evosuite": ("origin_1104", None),
}
METHODS = {"assertmate": ("assertmate", VERDICT), **BASELINES}
sys.path.insert(0, str(SCRIPTS))
from rq2_aggregate_runs import aggregate


def run_ids(value):
    ids = []
    for part in value.split(","):
        start, sep, end = part.partition("-")
        start, end = int(start), int(end if sep else start)
        if not 0 <= start <= end <= 5:
            raise argparse.ArgumentTypeError("Run numbers must be in ascending ranges within 0-5")
        ids.extend(range(start, end + 1))
    if len(set(ids)) != len(ids):
        raise argparse.ArgumentTypeError("Use 1-5 or a list such as 1,3,4")
    return ids


def predictions(path):
    with path.open(encoding="utf-8") as stream:
        ids = [json.loads(line)["id"] for line in stream if line.strip()]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError(f"Expected nonempty, unique prediction IDs in {path}")
    return set(ids)


def infer(args, run, dest, env):
    out = dest / "predictions"
    out.mkdir(parents=True, exist_ok=False)
    opts = ["--output_base", out, "--seed", str(887 + run), "--num_process", str(args.workers)]
    subprocess.run([args.py, RQ2 / "scripts/first_round_speak_up_rq2.py", *opts,
                    "--limit", str(args.limit), "--bug_ids", args.bug_ids], env=env, check=True)
    groups = [predictions(out / f"first_round_multiple_responses-{actor}Generator-results.jsonl")
              for actor in ("Naive", "RAG", "FourStepCoT")]
    if not groups[0] == groups[1] == groups[2]:
        raise ValueError(f"Agent IDs disagree in {out}")
    subprocess.run([args.py, DO / "scripts/multiple_inferences/judge_verdict_with_confidence_with_confidence.py",
                    *opts, "--dataset", "defects4j_integration", "--temperature", str(args.temperature)], env=env, check=True)
    if predictions(out / VERDICT) != groups[0]:
        raise ValueError(f"Judge IDs disagree with agent IDs in {out}")
    print(f"{out}: {len(groups[0])} verdicts")


def inject(args, method, run, dest, env):
    suites = dest / "suites"
    if method == "evosuite":
        source = SAVED / "evosuite-test-suites"
        selected = sorted(source.glob("*.tar.bz2"))
        if args.bug_ids:
            prefixes = tuple(b.replace("_", "-") + "f-" for b in args.bug_ids.split(","))
            selected = [p for p in selected if p.name.startswith(prefixes)]
        selected = selected[:args.limit or None]
        if not selected:
            raise ValueError("No matching EvoSuite suites")
        suites.mkdir(parents=True, exist_ok=False)
        for suite in selected:
            shutil.copyfile(suite, suites / suite.name)
        print(f"{suites}: {len(selected)} suites")
        return
    verdict = METHODS[method][1]
    if method != "assertmate":
        source = SAVED / "baseline_predictions"
    elif args.source == "saved":
        source = REPEATS / f"rq2_assertmate_run_{run}"
    else:
        source = dest / "predictions"
    subprocess.run([args.py, SCRIPTS / "evosuite_integrated_test_generator_param.py",
                    "--input", ROOT / "datasets/evosuite_prefixes/evosuite_generation_normal_inputs.jsonl",
                    "--responses", source / verdict, "--method", method,
                    "--output_dir", dest / "java", "--suite_dir", suites,
                    "--limit", str(args.limit), "--bug_ids", args.bug_ids],
                   env=env, check=True)


def d4j_env():
    env = os.environ.copy()
    paths = []
    for key, suffix in (("JAVA_HOME", "bin"), ("D4J_HOME", "framework/bin")):
        if env.get(key):
            paths.append(str(Path(env[key]).resolve() / suffix))
    env["PATH"] = os.pathsep.join(paths + [env["PATH"]])
    for tool in ("java", "run_bug_detection.pl", "run_mutation.pl"):
        if not shutil.which(tool, path=env["PATH"]):
            raise ValueError(f"{tool} not found. Check JAVA_HOME, D4J_HOME and PATH.")
    return env


def evaluate(args, method, dest):
    env = d4j_env()
    suites = dest / "suites"
    files = list(suites.glob("*.tar.bz2"))
    available = {f.name.split("-", 1)[0] for f in files}
    projects = [p for p in args.projects if p in available]
    if not projects:
        raise ValueError(f"No matching suites in {suites}. Run inject first.")
    reports = dest / "execution-reports" / METHODS[method][0]
    reports.mkdir(parents=True, exist_ok=False)
    count = sum(f.name.split("-", 1)[0] in projects for f in files)
    status = {"projects": projects, "suite_count": count, "stages": {}}
    state_file = dest / "evaluation.json"

    def execute(name, cmd):
        status["stages"][name] = None
        state_file.write_text(json.dumps(status, indent=2) + "\n")
        with (dest / f"{name}.log").open("wb") as log:
            proc = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        status["stages"][name] = proc.returncode
        state_file.write_text(json.dumps(status, indent=2) + "\n")
        if proc.returncode:
            raise RuntimeError(f"{name} exited with {proc.returncode}. See {log.name}")

    with tempfile.TemporaryDirectory(dir=dest) as work:
        for proj in projects:
            scratch = Path(work) / proj
            scratch.mkdir()
            (reports / proj).mkdir()
            execute(f"detection-{proj}", ["run_bug_detection.pl", "-p", proj, "-d", suites,
                                           "-o", reports / proj, "-t", scratch])
        execute("mutation", [args.py, SCRIPTS / "evosuite_executor_mutation_integrated.py",
                             "--suite_dir", suites, "--report_dir", reports, "--temp_dir", work,
                             "--projects", " ".join(projects), "--workers", str(args.workers)])
    print(f"Reports: {reports}")


def saved_assertmate_stats(run):
    directory = REPEATS / f"rq2_assertmate_run_{run}"
    projects = PROJECTS + ["Chart"] if run == 0 else PROJECTS
    key = "integrated" if run == 0 else "assertmate"
    base = directory / "execution-reports"
    if not (base / key).is_dir():
        raise ValueError(f"Run bash unpack_inputs.sh first. Expected {base / key}")
    row = aggregate(base, key, projects)
    package = directory.with_suffix(".tar.gz")
    filename = "metrics_12projects.json" if run == 0 else "metrics.json"
    with tarfile.open(package) as archive:
        reference = json.load(archive.extractfile(f"{directory.name}/{filename}"))
        if row != reference:
            raise ValueError(f"{package} and execution reports disagree")

    total = row["compile_rate"]["total"]
    if run == 0:
        row = {"method_dir": key, "mutation": row["mutation"]}
    else:
        with (directory / "per_id_results.csv").open(encoding="utf-8-sig", newline="") as stream:
            bugs = {case["bug_id"] for case in csv.DictReader(stream)}
        suites = row["test_suites"]
        suites["pr"] = (suites["pass_pass"] + suites["pass_fail"]) / total
        detection = row["bug_detection"]
        detection["total_bugs"] = len(bugs)
        detection["bdr"] = detection["detected_bugs"] / len(bugs)

    if run == 5:
        del row["mutation"]
    else:
        with (base / key / "test_outcomes.csv").open(encoding="utf-8", newline="") as stream:
            failures = sum(case["fixed"] == "compile_error" and case["project"] in projects
                           for case in csv.DictReader(stream))
        row["compilation"] = {"total": total, "reported_failures": failures,
                              "csr_estimate": (total - failures) / total}
    row["projects"] = projects
    return row


def saved_stats(method, run, projects):
    if method == "assertmate":
        return saved_assertmate_stats(run)
    key = METHODS[method][0]
    base = SAVED / "evosuite-execution-reports"
    if not (base / key).is_dir():
        raise ValueError(f"Run bash unpack_inputs.sh first. Expected {base / key}")
    row = aggregate(base, key, projects)
    if method == "chatassert-dc7b":
        detection = aggregate(SAVED / "chatassert_dc_7b_integrated-execution-reports",
                              "chatassert_integrated", projects)
        for k in ("compile_rate", "test_suites", "bug_detection"):
            row[k] = detection[k]
    row["projects"] = projects
    return row


def fresh_stats(method, dest):
    state = json.loads((dest / "evaluation.json").read_text())
    expected = {"mutation", *(f"detection-{p}" for p in state["projects"])}
    if set(state["stages"]) != expected or any(code != 0 for code in state["stages"].values()):
        raise ValueError(f"Check stage statuses in {dest / 'evaluation.json'} before aggregation")
    base = dest / "execution-reports"
    key = METHODS[method][0]
    for proj in state["projects"]:
        for name in ("bug_detection", "mutation"):
            if not (base / key / proj / name).is_file():
                raise FileNotFoundError(base / key / proj / name)
    row = aggregate(base, key, state["projects"])
    row["projects"] = state["projects"]
    return row


def summarize(rows):
    summary = {}
    for field, key in (("compile_rate", "rate"), ("compilation", "csr_estimate"),
                       ("test_suites", "pr"), ("bug_detection", "detected_bugs"),
                       ("bug_detection", "bdr"), ("mutation", "covered"),
                       ("mutation", "killed"), ("mutation", "kill_rate")):
        values = {run: r[field][key] for run, r in rows.items()
                  if r.get(field) and r[field].get(key) is not None}
        if values:
            name = "compile_rate" if key == "rate" else key
            summary[name] = {"runs": list(values), "mean": statistics.mean(values.values())}
            if len(values) > 1:
                summary[name]["sd"] = statistics.pstdev(values.values())
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["infer", "inject", "evaluate", "stats"])
    parser.add_argument("--method", choices=[*METHODS, "baselines", "all"],
                        help="Defaults to all for saved stats and assertmate otherwise")
    parser.add_argument("--runs", type=run_ids, default="1-5",
                        help="AssertMate runs, e.g. 1-5 or 1,3. Saved stats for 1-5 also include run 0.")
    parser.add_argument("--source", choices=["saved", "fresh"], help="Prediction source for inject, report source for stats")
    parser.add_argument("--out", type=Path, default=ROOT / "runs/RQ2", help="New experiment directory")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--bug-ids", default="", help="Comma-separated bug IDs for inference or injection")
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--temperature", type=float, default=1.0, help="Judge temperature")
    parser.add_argument("--projects", help="Defects4J evaluation projects, comma- or space-separated")
    args = parser.parse_args()
    args.py = os.environ.get("PY") or sys.executable
    saved_stats_requested = args.action == "stats" and args.source != "fresh"
    args.method = args.method or ("all" if saved_stats_requested else "assertmate")
    if 0 in args.runs and not (saved_stats_requested and args.method in ("assertmate", "all")):
        parser.error("Run 0 is only available for saved AssertMate statistics")
    if saved_stats_requested and set(args.runs) == set(range(1, 6)):
        args.runs.insert(0, 0)
    if args.action == "infer" and args.method != "assertmate":
        parser.error("infer generates AssertMate predictions only")
    if args.source and args.action not in ("stats", "inject"):
        parser.error("--source applies to stats and inject")
    args.source = args.source or "saved"
    if args.action == "inject" and args.source == "fresh" and args.method != "assertmate":
        parser.error("Use --source fresh only with AssertMate predictions")
    if args.limit < 0 or args.workers <= 0:
        parser.error("--limit must be nonnegative and --workers must be positive")
    args.bug_ids = ",".join(b.strip() for b in args.bug_ids.split(",") if b.strip())
    if (args.limit or args.bug_ids) and args.action not in ("infer", "inject"):
        parser.error("--limit and --bug-ids apply to infer and inject")
    if args.projects and args.action != "evaluate":
        parser.error("--projects applies to evaluate")
    args.projects = args.projects.replace(",", " ").split() if args.projects else PROJECTS
    if not set(args.projects) <= set(PROJECTS + ["Chart"]) or len(args.projects) != len(set(args.projects)):
        parser.error("Choose distinct Defects4J project names")
    args.out = args.out.resolve()
    if args.out.is_relative_to(ROOT) and not args.out.is_relative_to(ROOT / "runs"):
        parser.error("Place new outputs under runs/ or outside the checkout")
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(DO), str(INTEGRATION), env.get("PYTHONPATH", "")])
    methods = METHODS if args.method == "all" else BASELINES if args.method == "baselines" else [args.method]
    results = {}
    for method in methods:
        rows = {}
        for run in args.runs if method == "assertmate" else [None]:
            dest = args.out / method
            if run is not None:
                dest = dest / f"run_{run}"
            if not dest.resolve().is_relative_to(args.out):
                parser.error(f"Output resolves outside {args.out}: {dest}")
            if args.action == "infer":
                infer(args, run, dest, env)
            elif args.action == "inject":
                inject(args, method, run, dest, env)
            elif args.action == "evaluate":
                evaluate(args, method, dest)
            else:
                label = str(run) if run is not None else "single"
                rows[label] = (saved_stats(method, run, PROJECTS)
                               if args.source == "saved" else fresh_stats(method, dest))
        if rows:
            results[method] = {"runs": rows, "mean": summarize(rows)}
    if results:
        print(json.dumps({"source": args.source, "methods": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
