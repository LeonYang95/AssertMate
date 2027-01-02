import argparse
import ast
import gzip
import hashlib
import importlib.util
import json
import lzma
import math
import multiprocessing
import os
import re
import pickle
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict, deque
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[3]
DO = ROOT / "AssertMate"
UT = ROOT / "RQ1/scripts/test_execution"
DATA = ROOT / "datasets/human_written_prefixes"
sys.path[:0] = [str(ROOT), str(DO), str(UT), str(Path(__file__).resolve().parent)]

from summarize_single_perspective_variants import DEFAULT_RESULTS, SETTINGS, post_metrics, pre_metrics

ACTORS = {"CoTA-only": "FourStepCoTGenerator", "CGA-only": "NaiveGenerator", "RAGA-only": "RAGGenerator"}
SLOTS = ("Alice", "Bob", "Charlie")
PARSER_LOCK = threading.Lock()
D4J_REV = "a83e47921152721569cb95d6d7b91c4be277d940"
EXCLUDED = {"Mockito_18", "Mockito_1", "Mockito_22", "Math_100", "Mockito_24"}
INPUT = DATA / "defects4j_inputs.jsonl"
RANK = DATA / "defects4j_in_project-bm25-retrieval_results.jsonl"
SOURCE = DATA / "defects4j_all_uts.jsonl.xz"
EVAL = DATA / "evaluation/defects4j_inputs.jsonl"
PAIRS = DATA / "evaluation/RQ1_FM_TP_pair_ids.txt"
BUGS = DATA / "evaluation/RQ1_bug_ids.txt"
CONFIG = DO / "config/basic_config.yaml"
INPUT_FILES = (INPUT, RANK, SOURCE, EVAL, PAIRS, BUGS, CONFIG)


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


class OrderedCursor:
    def __init__(self, query):
        import tree_sitter
        self.cursor = tree_sitter.QueryCursor(query)

    def captures(self, node):
        groups = self.cursor.captures(node)
        return {k: sorted(v, key=lambda x: (x.start_byte, x.end_byte)) for k, v in groups.items()}


def adapted_module(name, path):
    import tree_sitter
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    source = path.read_text(encoding="utf-8")
    source = source.replace("from dotmap import DotMap\n", "")
    if not hasattr(tree_sitter.Query, "captures"):
        module._QueryCursor = OrderedCursor
        source = re.sub(r"\b(query|query_obj)\.captures\(", r"_QueryCursor(\1).captures(", source)
    sys.modules[name] = module
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


def load_inputs():
    with (ROOT / "datasets/dual_instances.pkl").open("rb") as stream:
        data = pickle.load(stream)
    pairs = {pair[1][0].id: pair for pair in data}
    with EVAL.open(encoding="utf-8") as stream:
        comparison = {i: json.loads(line) for i, line in enumerate(stream) if i in pairs}
    eligible = {i: r for i, r in comparison.items() if r["bug_id"] not in EXCLUDED}
    valid = set(BUGS.read_text().split())
    if len(data) != len(pairs) or set(pairs) != set(map(int, PAIRS.read_text().split())):
        raise ValueError("Unexpected RQ1 input IDs")
    if (len(pairs), len(eligible), len(valid)) != (667, 646, 112):
        raise ValueError("Unexpected RQ1 evaluation set")
    for i, row in eligible.items():
        target = pairs[i][1][0]
        if (target.bug_id != row["bug_id"] or target.focal_method != row["focal_method"]
                or row["parent_test_case"] not in row["test_class"]["text"]):
            raise ValueError(f"Misaligned UTExecutor input {i}")
    return pairs, eligible, valid


def expected_kind(expected):
    if expected in ("assertTrue", "assertFalse"):
        return "Boolean"
    if expected in ("assertNull", "assertNotNull"):
        return "NullValue"
    return "Equals"


def actor_call(agent, pair):
    (retrieved, *_), (target, expected, *_) = pair
    method = getattr(agent, "generate_assert" + expected_kind(expected) + "_multiple")
    return method(focal_method_name=target.focal_method_name, focal_method=target.focal_method,
                  focal_class_fields=list(target.focal_class_fields),
                  focal_class_methods=[m for m in target.focal_class_methods if "public" in m],
                  test_class_fields=list(target.test_class_fields), test_prefix=target.test_prefix,
                  retrieved_test_case=retrieved.test_case, retrieved_focal_method=retrieved.focal_method,
                  cot_cache=None, expected_value_type="boolean" if expected_kind(expected) == "Boolean" else None,
                  actual_value=target.actual_value, prefix=False)


@lru_cache(maxsize=1)
def classes():
    adapted_module("utils.postprocessing", DO / "utils/postprocessing.py")
    from agents import Generator_Impls
    judge = adapted_module("agents.Judge", DO / "agents/Judge.py")
    return {n: getattr(Generator_Impls, n) for n in ACTORS.values()}, judge.Judge


def rank(responses, probs):
    from utils.postprocessing import extract_assertion_from_response
    with PARSER_LOCK:
        for i in sorted(range(len(probs)), key=probs.__getitem__, reverse=True):
            if "<expected_value>" not in extract_assertion_from_response(responses[i]):
                break
        else:
            i = 0
        assertion = extract_assertion_from_response(responses[i], normalize=False)
    return dict(index=i, assertion=assertion, confidence=probs[i])


def stage_seed(seed, setting, case, group, stage):
    if not (0 <= case < 1000 and 0 <= group <= 3 and 0 <= stage < 5):
        raise ValueError("Invalid request coordinates")
    stream = (seed * len(SETTINGS) + SETTINGS.index(setting)) * 1000 + case
    return ((stream * 4 + group) * 5 + stage) * 8


def settings(args):
    import yaml
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["deepseek"]
    endpoint = args.api_base.rstrip("/") + "/"
    url = urlsplit(endpoint)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Use a plain API endpoint and set credentials separately")
    ckpt = Path(args.tokenizer or cfg["checkpoint_home"]).expanduser().resolve()
    if not (ckpt / "tokenizer_config.json").is_file():
        raise FileNotFoundError("Specify a local tokenizer with --tokenizer or R18_TOKENIZER")
    return dict(model=args.model or cfg["model"], endpoint=endpoint, checkpoint=str(ckpt),
                temperature=cfg["temperature"], max_tokens=cfg["max_tokens"],
                eos=cfg["eos"], header=cfg["response_header"])


def connect(cfg):
    import httpx
    from openai import OpenAI
    from transformers import AutoTokenizer
    token = os.environ.get("R18_API_KEY")
    if not token and os.getenv("R18_API_KEY_FILE"):
        token = Path(os.environ["R18_API_KEY_FILE"]).read_text().strip()
    token = token or os.getenv("ASSERTMATE_API_KEY")
    url = urlsplit(cfg["endpoint"])
    if token and url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Use a protected transport for credentials")
    client = OpenAI(base_url=cfg["endpoint"], api_key=token or "EMPTY", max_retries=0,
                    http_client=httpx.Client(trust_env=False, follow_redirects=False), timeout=600.0)
    try:
        entry = next((m for m in client.models.list(timeout=10).data if m.id == cfg["model"]), None)
    except Exception as e:
        client.close()
        raise RuntimeError(f"Service discovery failed ({type(e).__name__})") from None
    if entry is None:
        client.close()
        raise RuntimeError("Requested model is not advertised by the service")
    tokenizer = AutoTokenizer.from_pretrained(cfg["checkpoint"], local_files_only=True, trust_remote_code=False)
    if not tokenizer.chat_template:
        client.close()
        raise ValueError("Missing tokenizer chat template")
    return client, tokenizer, getattr(entry, "max_model_len", None)


class Backend:
    def __init__(self, connection, cfg, log, seed, setting, case, group):
        self.client, self.tokenizer, self.context = connection
        self.cfg, self.log = cfg, log
        self.coords = seed, setting, case, group
        self.calls = []

    def call(self, kind, **kwargs):
        seed = stage_seed(*self.coords, len(self.calls))
        kwargs.update(model=self.cfg["model"], stop=self.cfg["eos"], seed=seed)
        event = dict(time=stamp(), coords=self.coords, stage=len(self.calls), kind=kind, request=kwargs)
        start = time.monotonic()
        try:
            api = self.client.chat.completions if kind == "chat" else self.client.completions
            response = api.create(**kwargs)
            event.update(response_id=response.id, model=response.model, fingerprint=getattr(response, "system_fingerprint", None),
                         usage=response.usage.model_dump() if response.usage else None,
                         choices=[dict(index=c.index, reason=c.finish_reason,
                                       text=c.message.content if kind == "chat" else c.text,
                                       logprobs=c.logprobs.model_dump() if c.logprobs else None)
                                  for c in response.choices])
            if not response.id or response.model != self.cfg["model"]:
                raise ValueError("Unexpected model or response id")
            expected = kwargs.get("n", 1)
            choices = sorted(response.choices, key=lambda c: c.index)
            if [c.index for c in choices] != list(range(expected)):
                raise ValueError("Incomplete or duplicate choice indices")
            if any(c.finish_reason not in ("stop", "length") for c in choices):
                raise ValueError("Interrupted generation")
            call = dict(kind=kind, seed=seed, request_id=response.id, choices=expected)
            if kind == "sample":
                call["v1_child_seeds"] = [seed + j for j in range(expected)]
            self.calls.append(call)
            return choices
        except Exception as e:
            event.update(error=type(e).__name__, status=getattr(e, "status_code", None))
            raise RuntimeError(f"Backend failure: {type(e).__name__} at {self.coords}, stage {len(self.calls)}") from None
        finally:
            event["elapsed"] = time.monotonic() - start
            self.log(event)

    def prompt(self, messages, prefix):
        value = self.tokenizer.apply_chat_template(messages, tokenize=False)
        return value + self.cfg["header"] + prefix

    def get_response(self, messages):
        result = self.call("chat", messages=messages, temperature=self.cfg["temperature"],
                           max_tokens=self.cfg["max_tokens"])[0].message.content
        if not result:
            raise RuntimeError("Empty reasoning turn")
        return result

    def get_response_with_prefix(self, messages, prefix):
        choice = self.call("verdict", prompt=self.prompt(messages, prefix), max_tokens=4096)[0]
        if not choice.text:
            raise RuntimeError("Empty Judge completion")
        return prefix + choice.text

    def get_multiple_responses_with_prefix(self, messages, prefix):
        from agents.base.llm import DeepSeek
        choices = self.call("sample", prompt=self.prompt(messages, prefix), n=5, temperature=1.0,
                            logprobs=1, max_tokens=1024)
        scores = []
        for c in choices:
            if not c.text or c.logprobs is None:
                raise RuntimeError("Empty completion or missing logprobs")
            tokens, logps = c.logprobs.tokens, c.logprobs.token_logprobs
            if not tokens or len(tokens) != len(logps) or any(p is None or not math.isfinite(p) for p in logps):
                raise ValueError("Incomplete token confidence data")
            score = float(DeepSeek.analyze_prob(self, tokens, logps))
            if not math.isfinite(score):
                raise ValueError("Empty confidence interval")
            scores.append(score)
        return [prefix + c.text for c in choices], scores


def sample_case(pair, setting, backend_factory):
    actors, _ = classes()
    member = ACTORS[setting]
    groups = []
    for g, slot in enumerate(SLOTS):
        model = backend_factory(g)
        responses, probs = actor_call(actors[member](model), pair)
        expected = (["chat"] * 3 if setting == "CoTA-only" else []) + ["sample"]
        if [c["kind"] for c in model.calls] != expected or len(responses) != 5 or len(probs) != 5:
            raise RuntimeError("Wrong stage count or sample budget")
        groups.append(dict(slot=slot, member=member, responses=responses, probs=probs, calls=model.calls,
                           winner=rank(responses, probs)))
    if len({g["calls"][-1]["seed"] for g in groups}) != 3 or len({g["calls"][-1]["request_id"] for g in groups}) != 3:
        raise RuntimeError("Repeated sample stream")
    return groups


def judge_case(pair, groups, backend_factory):
    _, judge = classes()
    t, y, *_ = pair[1]
    model = backend_factory(3)
    if [g["slot"] for g in groups] != list(SLOTS):
        raise ValueError("Wrong Judge inputs")
    statements = {g["slot"]: g["winner"]["assertion"] for g in groups}
    confidences = {g["slot"]: g["winner"]["confidence"] for g in groups}
    agent = judge(model)
    response = agent.verdict_with_confidence_score(focal_method=t.focal_method, test_prefix=t.test_prefix,
                                                  member_response=statements, confidences=confidences, expected_value=y)
    if [c["kind"] for c in model.calls] != ["chat", "verdict"] or len(agent.history) != 4:
        raise RuntimeError("Wrong Judge rounds")
    return dict(response=response, calls=model.calls, statements=statements, confidences=confidences, history=agent.history)


def java_settings(args):
    if not args.d4j:
        raise ValueError("Set R18_D4J or --d4j to the Defects4J v2.0.1 checkout, or use --inference-only")
    home = Path(args.d4j).expanduser().resolve()
    revision = subprocess.check_output(["git", "-C", str(home), "rev-parse", "HEAD"], text=True).strip()
    if revision != D4J_REV or not os.access(home / "framework/bin/defects4j", os.X_OK):
        raise ValueError("Expected Defects4J v2.0.1")
    jdk = Path(args.jdk or home.parent / "jdk8").resolve()
    if 'JAVA_VERSION="1.8.' not in (jdk / "release").read_text():
        raise ValueError("Expected JDK 8")
    repos = home / "project_repos"
    if not (repos / "README").is_file():
        repos = home.parent / "project_repos"
    repos = Path(os.getenv("R18_REPO_DIR", os.getenv("REPO_DIR", repos))).resolve()
    if not (repos / "README").is_file():
        raise ValueError("Set R18_REPO_DIR to the local Defects4J project repositories")
    tmp = Path(args.work_dir or home.parent / "tmp").resolve()
    tmp.mkdir(parents=True, exist_ok=True)
    return dict(home=str(home), revision=revision, jdk=str(jdk), repos=str(repos), tmp=str(tmp))


def java_environment(cfg, tmp):
    home = Path(cfg["home"])
    path = [Path(cfg["jdk"]) / "bin", home / "framework/bin", home / "major/bin", home.parent / "bin",
            os.environ.get("PATH", os.defpath)]
    perl = os.getenv("PERL5LIB", str(home.parent / "perl5/lib/perl5"))
    return dict(HOME=tmp, PATH=os.pathsep.join(map(str, path)), TMPDIR=tmp, TMP=tmp, TEMP=tmp,
                D4J_TMP_DIR=tmp, PROG_ROOT=str(Path(tmp) / "d4j"), LANG="C.UTF-8", LC_ALL="C.UTF-8",
                TZ="America/Los_Angeles", JAVA_HOME=cfg["jdk"], REPO_DIR=cfg["repos"], PERL5LIB=perl,
                GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file", GRADLE_USER_HOME=str(Path(tmp) / ".gradle"),
                JAVA_TOOL_OPTIONS=f"-Djava.io.tmpdir={tmp} -Duser.home={tmp} -XX:-UsePerfData -XX:ActiveProcessorCount=2")


def relative_java(row, key):
    absolute = row[key]
    stem = "/d4j_projects/" + row["bug_id"] + "/fixed/"
    if absolute.count(stem) != 1:
        raise ValueError("Invalid Defects4J path")
    rel = Path(absolute.split(stem)[1])
    if rel.is_absolute() or ".." in rel.parts or rel.suffix != ".java":
        raise ValueError("Invalid Java filename")
    return str(rel)


def run_java(args, cwd, env, log, tag, timeout=900):
    start = time.monotonic()
    process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except BaseException:
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                stdout, stderr = process.communicate()
            log(dict(tag=tag, pid=process.pid, interrupted=True, stdout=stdout.decode(errors="replace"),
                     stderr=stderr.decode(errors="replace")))
        raise
    failing = cwd / "failing_tests"
    log(dict(tag=tag, args=args, pid=process.pid, code=process.returncode, elapsed=time.monotonic()-start,
             stdout=stdout.decode(errors="replace"), stderr=stderr.decode(errors="replace"),
             failing_tests=failing.read_text(errors="replace") if args[1] == "test" and failing.is_file() else None))
    if process.returncode < 0 or any(w in stderr.lower() for w in (b"no space left", b"outofmemoryerror",
            b"could not resolve", b"unknownhostexception", b"permission denied", b"could not download")):
        raise RuntimeError(f"Environment failure during {tag}")
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


@contextmanager
def checkout(env, bug, version, log):
    if not re.fullmatch(r"[A-Za-z]+_\d+", bug) or version not in {"fixed", "buggy"}:
        raise ValueError("Invalid Defects4J target")
    project, index = bug.split("_")
    root = Path(env["TMPDIR"])
    work = root / bug / version
    work.parent.mkdir(exist_ok=True)
    if bug == "Compress_19" and len(os.fsencode(work / "target/test-classes/test1.xml")) > 100:
        raise ValueError("Compress_19 requires a shorter --work-dir")
    cmd = ["defects4j", "checkout", "-p", project, "-v", index + version[0], "-w", str(work)]
    tag = f"{bug}/{version}"
    if run_java(cmd, root, env, log, tag + "/checkout").returncode or not (work / ".defects4j.config").is_file():
        raise RuntimeError(f"Checkout failed for {tag}")
    result = run_java(["defects4j", "test"], work, env, log, tag + "/baseline")
    if (result.returncode or not re.fullmatch(rb"Failing tests: \d+\n(?:.*\n)*", result.stdout)
            or (version == "fixed") != (result.stdout == b"Failing tests: 0\n")):
        raise RuntimeError(f"Unmodified subject failed baseline validation at {tag}")
    yield work


@lru_cache(maxsize=1)
def executor():
    from loguru import logger
    from AssertMate.data.defects4j import restore_prediction
    path = UT / "utils/UTExecutor.py"
    tree = ast.parse(path.read_text())
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in {"cal_pass_rate", "bug_detect", "_build_test_case"}]
    if len(functions) != 3:
        raise ValueError("Missing UTExecutor functions")
    analyzer = adapted_module("utils.JavaAnalyzer", UT / "utils/JavaAnalyzer.py")
    namespace = dict(os=os, Path=Path, hashlib=hashlib, Counter=Counter, logger=logger,
                     restore_prediction=restore_prediction,
                     boolean_expected_value=["assertTrue", "assertFalse"],
                     nullable_expected_value=["assertNull", "assertNotNull"])
    for name in ("extract_assertion_from_response", "replace_assertion", "find_params_in_assertion"):
        namespace[name] = getattr(analyzer, name)
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


def evaluate(work, env, log, tag, target, expected, comparison, response, valid):
    ns = executor()
    i, bug = target["id"], comparison["bug_id"]
    version = work.name
    path = work / relative_java(comparison, "test_file")
    if (work.parent.name != bug or work.resolve() not in path.resolve().parents or not path.is_file()
            or not path.resolve().is_relative_to(Path(env["TMPDIR"]).resolve())):
        raise RuntimeError(f"Unsafe mapped path at {tag}")
    previous = path.read_bytes()
    current = Path.cwd()
    event = {"ran": False, "executed_pass": False}

    def run(command, **kwargs):
        if command != ["defects4j", "test"] or Path.cwd() != work or event["ran"]:
            raise RuntimeError("Unexpected evaluation command")
        event["ran"] = True
        event["injected_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        failures = work / "failing_tests"
        if failures.is_file():
            failures.unlink()
        result = run_java(["defects4j", "test"], work, env, log, tag)
        event.update(returncode=result.returncode, executed_pass=result.stdout == b"Failing tests: 0\n")
        if result.returncode == 0 and not result.stdout.startswith(b"Failing tests: "):
            raise RuntimeError(f"Unparseable test result at {tag}")
        if result.returncode != 0 and not re.search(
                rb"compilation failed|compile failed|cannot compile|javac.*error|error:|compile.tests failed",
                result.stderr + result.stdout, re.I):
            raise RuntimeError(f"Unclassified Defects4J failure at {tag}")
        return result

    ns.update(comparison_group={i: dict(comparison, test_file=str(path), buggy_test_file=str(path))},
              d4j_project_base=str(work.parent.parent), valid_bug_ids=valid,
              subprocess=SimpleNamespace(run=run, PIPE=subprocess.PIPE))
    record = dict(id=i, focal_method=target["focal_method"], expected_value=expected,
                  test_prefix=target["test_prefix"], response=response)
    try:
        if version == "fixed":
            res = ns["cal_pass_rate"]([record])
            event.update(bug=bug, compiled=i in res["compiled-ids"], passed=i in res["passed-ids"],
                         correct=i in res["corrected-ids"], buggy_assertion=False)
        else:
            event.update(buggy_assertion=i in ns["bug_detect"]([record]))
        if not event["ran"]:
            if expected not in {"assertNull", "assertNotNull", "assertTrue", "assertFalse"} and "assertEquals" not in target["test_prefix"]:
                event["not_run_reason"] = "input_missing_assertEquals"
            elif not ns["extract_assertion_from_response"](response):
                event["not_run_reason"] = "no_extracted_assertion"
            else:
                event["not_run_reason"] = "test_injection_skipped"
    finally:
        os.chdir(current)
        if path.read_bytes() != previous:
            path.write_bytes(previous)
    return event


def evaluate_batch(folder, cfg, batch, tasks, valid, before):
    bug = tasks[0][2]["bug_id"]
    phase = "pre" if before else "post"
    versions = ("fixed", "buggy") if not before and bug in valid else ("fixed",)
    output = {}
    path = folder / "java" / f"{phase}-{batch}.jsonl.gz"
    with tempfile.TemporaryDirectory(dir=cfg["tmp"], prefix="r") as tmp, gzip.open(path, "xt", encoding="utf-8") as stream:
        env = java_environment(cfg, tmp)

        def log(event):
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")

        for version in versions:
            with checkout(env, bug, version, log) as work:
                for target, expected, comparison, texts in tasks:
                    for name, text in texts.items():
                        key = name, target["id"]
                        tag = f"{phase}/{name}/{key[1]}/{version}"
                        if before:
                            output[key] = []
                            for g, statement in enumerate(text):
                                response = f"```java\n{statement}\n```" if statement else ""
                                outcome = evaluate(work, env, log, f"{tag}/{g}", target, expected, comparison, response, valid)
                                output[key].append(outcome)
                        else:
                            outcome = evaluate(work, env, log, tag, target, expected, comparison, text, valid)
                            if version == "fixed":
                                output[key] = outcome
                            else:
                                output[key].update(buggy_assertion=outcome["buggy_assertion"], buggy=outcome)
    return output


CHUNK = {"Closure": 3, "Lang": 8, "Math": 5, "Mockito": 2, "Time": 6}


def chunks(ids, eligible):
    by_bug = defaultdict(list)
    for i in ids:
        if i in eligible:
            by_bug[eligible[i]["bug_id"]].append(i)
    batches = {}
    for bug, cases in by_bug.items():
        n = CHUNK.get(bug.split("_")[0], 10)
        for start in range(0, len(cases), n):
            batches[bug + "-" + str(start)] = cases[start:start+n]
    return batches


def payload(ids, pairs, eligible, values, before):
    tasks = []
    for i in ids:
        target, expected = pairs[i][1][:2]
        test = dict(id=i, focal_method=target.focal_method, test_prefix=target.test_prefix)
        texts = {}
        for setting in ACTORS:
            if before:
                texts[setting] = [g["winner"]["assertion"] for g in values[setting, i]]
            else:
                texts[setting] = values[setting, i]["response"]
        tasks.append((test, expected, eligible[i], texts))
    return tasks


class RequestLog:
    def __init__(self, stream):
        self.stream = stream
        self.lock = threading.Lock()
        self.seeds = set()
        self.requests = set()
        self.counts = Counter()
        self.samples = Counter()

    def __call__(self, event):
        with self.lock:
            self.stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
            self.stream.flush()
            if "error" in event:
                return
            request_id = event["response_id"]
            seed = event["request"]["seed"]
            count = event["request"].get("n", 1)
            streams = range(seed, seed + count)
            if request_id in self.requests or not self.seeds.isdisjoint(streams):
                raise ValueError("Repeated request ID or sampling stream")
            self.requests.add(request_id)
            self.seeds.update(streams)
            self.counts[event["kind"]] += 1
            if event["kind"] == "sample":
                self.samples[event["coords"][1]] += count


class Round:
    def __init__(self, args, seed, inputs, config, connection, java):
        self.args, self.seed = args, seed
        self.config, self.connection, self.java = config, connection, java
        self.pairs, eligible, self.valid = inputs
        self.folder = args.output_dir / ("smoke" if args.smoke else f"round-{seed}")
        self.ids = [60, 61, 65] if args.smoke else sorted(self.pairs)
        self.eligible = {i: eligible[i] for i in self.ids if i in eligible}
        if args.smoke:
            self.valid = self.valid & {r["bug_id"] for r in self.eligible.values()}
        self.batches = chunks(self.ids, self.eligible) if java else {}
        self.keys = [(name, i) for i in self.ids for name in SETTINGS]

    def describe(self, key):
        name, i = key
        return dict(setting=name, seed=self.seed, id=i, bug=self.pairs[i][1][0].bug_id,
                    evaluated=i in self.eligible, phase=self.folder.name)

    def infer(self, key, candidates):
        name, i = key

        def backend(group):
            return Backend(self.connection, self.config, self.log, self.seed, name, i, group)

        if candidates is None:
            return sample_case(self.pairs[i], name, backend)
        return judge_case(self.pairs[i], candidates[key], backend)

    def stage(self, threads, processes, candidates=None):
        before = candidates is None
        label = "candidates" if before else "verdicts"
        remaining = {k: len(ids) * len(SETTINGS) for k, ids in self.batches.items()}
        index = {i: k for k, ids in self.batches.items() for i in ids}
        todo, ready = deque(self.keys), deque()
        api, java, values, scores = {}, {}, {}, {}
        try:
            while todo or ready or api or java:
                while todo and len(api) < self.args.clients and len(api) + len(java) < self.args.jobs:
                    key = todo.popleft()
                    api[threads.submit(self.infer, key, candidates)] = key
                while ready and len(api) + len(java) < self.args.jobs:
                    batch = ready.popleft()
                    tasks = payload(self.batches[batch], self.pairs, self.eligible, values, before)
                    future = processes.submit(evaluate_batch, self.folder, self.java, batch, tasks, self.valid, before)
                    java[future] = batch
                done, _ = wait([*api, *java], return_when=FIRST_COMPLETED)
                for future in done:
                    result = future.result()
                    if future in java:
                        java.pop(future)
                        scores.update(result)
                        continue
                    key = api.pop(future)
                    values[key] = result
                    if key[1] in index:
                        batch = index[key[1]]
                        remaining[batch] -= 1
                        if not remaining[batch]:
                            ready.append(batch)
                    if len(values) % 30 == 0 or len(values) == len(self.keys):
                        print(stamp(), self.folder.name, label, len(values), "/", len(self.keys), flush=True)
        finally:
            for future in [*api, *java]:
                future.cancel()

        records = self.folder / "records"
        generated = [dict(**self.describe(k), groups=values[k]) if before
                     else dict(**self.describe(k), **values[k]) for k in self.keys]
        save(records / f"{label}.json", generated)
        if not self.java:
            return values, {}
        expected = [k for k in self.keys if k[1] in self.eligible]
        if set(scores) != set(expected):
            raise ValueError(f"Incomplete execution for {label}")
        if before:
            rows = [dict(**self.describe(k), groups=scores[k], oracle_pass=any(g["passed"] for g in scores[k]))
                    for k in expected]
            save(records / "pre_judge.json", rows)
        else:
            save(records / "post_judge.json", [dict(**self.describe(k), outcome=scores[k]) for k in expected])
        by_setting = {name: {} for name in SETTINGS}
        for (name, i), result in scores.items():
            by_setting[name][i] = result
        return values, by_setting

    def run(self, metadata):
        self.folder.mkdir(parents=True)
        (self.folder / "records").mkdir()
        if self.java:
            (self.folder / "java").mkdir()
        plan = dict(seed=self.seed, ids=self.ids, scored_ids=sorted(self.eligible), valid=sorted(self.valid),
                    runs=[[s, self.seed] for s in SETTINGS], started=stamp(), **metadata)
        save(self.folder / "plan.json", plan)
        with gzip.open(self.folder / "api.jsonl.gz", "xt", encoding="utf-8", compresslevel=2) as stream, \
                ThreadPoolExecutor(max_workers=self.args.clients) as threads, \
                ProcessPoolExecutor(max_workers=self.args.jobs, mp_context=multiprocessing.get_context("spawn")) as processes:
            self.log = RequestLog(stream)
            candidates, pre = self.stage(threads, processes)
            if self.log.samples != dict.fromkeys(SETTINGS, 15 * len(self.ids)):
                raise ValueError("Incomplete candidate budget")
            runs = [dict(seed=self.seed, setting=name, pre=pre_metrics(pre[name])) for name in pre]
            if self.java:
                save(self.folder / "pre_metrics.json", runs)
            _, post = self.stage(threads, processes, candidates)
            for row in runs:
                row["post"] = post_metrics(post[row["setting"]], self.valid)
        n = len(self.ids)
        if self.log.counts != {"chat": 12 * n, "sample": 9 * n, "verdict": 3 * n}:
            raise ValueError("Unexpected agent or Judge round count")
        paths = [self.folder / "api.jsonl.gz", *(self.folder / "records").glob("*.json")]
        traces = {str(p.relative_to(self.folder)): digest(p) for p in paths}
        result = dict(seed=self.seed, phase=self.folder.name, samples=self.log.samples, calls=self.log.counts,
                      runs=runs, finished=stamp(), traces=traces)
        name = "completed.json" if self.java else "inference.json"
        save(self.folder / (name + ".tmp"), result)
        (self.folder / (name + ".tmp")).rename(self.folder / name)
        print(stamp(), self.folder / name, flush=True)


def parse_args():
    parser = argparse.ArgumentParser(description="Run single-perspective variants, confidence reranking and Judge")
    parser.add_argument("--seeds", nargs="+", type=int, default=[888, 889, 890, 891, 892])
    parser.add_argument("--smoke", action="store_true", help="Run three examples with seed 887")
    parser.add_argument("--inference-only", action="store_true", help="Skip Defects4J and metrics")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--clients", type=int, default=10, help="Maximum concurrent model requests")
    parser.add_argument("--jobs", type=int, default=16, help="Total simultaneous model and Java jobs")
    parser.add_argument("--model", default=os.getenv("R18_MODEL", os.getenv("ASSERTMATE_MODEL")))
    parser.add_argument("--api-base", default=os.getenv("R18_API_BASE", os.getenv("ASSERTMATE_BASE_URL", "http://127.0.0.1:8000/v1")),
                        help="OpenAI-compatible endpoint, credentials via R18_API_KEY or R18_API_KEY_FILE")
    parser.add_argument("--tokenizer", default=os.getenv("R18_TOKENIZER", os.getenv("ASSERTMATE_TOKENIZER")), help="Local tokenizer directory")
    parser.add_argument("--d4j", default=os.getenv("R18_D4J", os.getenv("D4J_HOME")), help="Defects4J v2.0.1 checkout")
    parser.add_argument("--jdk", default=os.getenv("R18_JDK", os.getenv("JAVA_HOME")))
    parser.add_argument("--work-dir", default=os.getenv("R18_TMPDIR"), help="Short path for temporary checkouts")
    args = parser.parse_args()
    args.output_dir = args.output_dir.resolve()
    if not 1 <= args.clients <= args.jobs <= 16:
        parser.error("Expected 1 <= clients <= jobs <= 16")
    if args.smoke:
        args.seeds = [887]
    if len(set(args.seeds)) != len(args.seeds) or any(s < 0 or s >= 2**63 // 480000 for s in args.seeds):
        parser.error("Provide distinct nonnegative seeds within the model's seed range")
    for seed in args.seeds:
        target = args.output_dir / ("smoke" if args.smoke else f"round-{seed}")
        if target.exists():
            parser.error(f"{target} already exists. Choose new seeds or another --output-dir")
    return args


def main():
    os.umask(0o077)
    args = parse_args()
    java = None if args.inference_only else java_settings(args)
    config = settings(args)
    inputs = load_inputs()
    classes()
    revision = None
    if (ROOT / ".git").exists():
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    model = {k: v for k, v in config.items() if k != "endpoint"}
    model.update(endpoint_sha256=hashlib.sha256(config["endpoint"].encode()).hexdigest(),
                 sampling=dict(n=5, temperature=1.0, max_tokens=1024, logprobs=1),
                 judge=dict(max_tokens=4096, temperature="server default"))
    metadata = dict(revision=revision, script_sha256=digest(Path(__file__)), model=model, java=java,
                    settings=ACTORS, groups=3, group_size=5, clients=args.clients, jobs=args.jobs,
                    inputs={str(p.relative_to(ROOT)): digest(p) for p in INPUT_FILES})
    connection = connect(config)
    try:
        for seed in args.seeds:
            Round(args, seed, inputs, config, connection, java).run(metadata)
    finally:
        connection[0].close()


if __name__ == "__main__":
    main()
