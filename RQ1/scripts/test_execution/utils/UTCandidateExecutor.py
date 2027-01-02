#!/usr/bin/env python3
"""Execute every assertion candidate and summarize RQ3 probability-based reranking baselines.

The input can contain either a packed candidate pool (``responses``/``probs``)
or one candidate (``response``/``prob``) per JSONL row.  One output JSONL row is
written per candidate so long runs can be resumed safely.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from AssertMate.data.defects4j import restore_prediction

logger = logging.getLogger(__name__)

BOOLEAN_EXPECTED_VALUES = {"assertTrue", "assertFalse"}
NULLABLE_EXPECTED_VALUES = {"assertNull", "assertNotNull"}
DEFAULT_EXCLUDED_BUG_IDS = {"Mockito_18", "Mockito_1", "Mockito_22", "Math_100", "Mockito_24"}
DEFAULT_VALID_BUG_IDS = set(
    "Closure_144,Closure_80,Closure_142,Closure_169,Closure_66,Closure_56,"
    "Compress_15,Compress_40,Compress_16,Compress_6,Compress_11,Compress_47,"
    "Compress_42,Compress_13,Codec_4,Chart_20,Chart_12,Chart_11,Chart_16,"
    "Chart_8,Chart_15,Cli_32,Cli_19,Cli_18,Cli_17,Math_69,Math_37,Math_99,"
    "Math_5,Math_96,Math_11,Math_72,Math_94,Math_6,Math_27,Math_30,Math_57,"
    "Math_47,Math_63,Math_74,Math_46,Math_92,Math_15,Time_26,Time_15,Time_17,"
    "Time_12,Time_14,Lang_3,Lang_34,Lang_4,Lang_36,Lang_40,Lang_15,Lang_53,"
    "Lang_29,Lang_14,Lang_7,Lang_30,Lang_24,Lang_11,Jsoup_58,Jsoup_11,"
    "Jsoup_45,Jsoup_73,Jsoup_67,Jsoup_48,Jsoup_65,Jsoup_77,Jsoup_31,Jsoup_3,"
    "Jsoup_16,Jsoup_18,Jsoup_4,Jsoup_28,Jsoup_52,Jsoup_76,Jsoup_64,Jsoup_33,"
    "Jsoup_20,Jsoup_1,Jsoup_42,Jsoup_15,Jsoup_24,Jsoup_25,Jsoup_61,Jsoup_44,"
    "Jsoup_17,Jsoup_69,Jsoup_93,Jsoup_14,Jsoup_38,Jsoup_39,Jsoup_83,Jsoup_35,"
    "Jsoup_21,Jsoup_82,Jsoup_9,Jsoup_30,Jsoup_27,Jsoup_2,Jsoup_51,Jsoup_75,"
    "Csv_3,Csv_14,Csv_15,Mockito_30,Mockito_26,Mockito_11,Mockito_24,"
    "Collections_26,Collections_27".split(",")
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as reader:
        for line_number, line in enumerate(reader, 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
    return rows


def load_comparison(path: Path) -> dict[int, dict[str, Any]]:
    comparison: dict[int, dict[str, Any]] = {}
    for line_index, row in enumerate(read_jsonl(path)):
        instance_id = int(row.get("id", line_index))
        if instance_id in comparison:
            raise ValueError(f"{path}: duplicate comparison id {instance_id}")
        comparison[instance_id] = row
    return comparison


def load_test_prefixes(paths: Iterable[Path]) -> dict[int, str]:
    prefixes: dict[int, str] = {}
    for path in paths:
        for row in read_jsonl(path):
            if "id" in row and row.get("test_prefix"):
                prefixes[int(row["id"])] = row["test_prefix"]
    return prefixes


def normalize_score(value: Any) -> float | None:
    if value is None:
        return None
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    return score if math.isfinite(score) else None


def strip_unfinished_thinking(response: str) -> str:
    if not response.startswith("<think>"):
        return response
    end = response.find("</think>")
    return response[end + len("</think>") :] if end >= 0 else ""


def extract_assertion(response: str) -> str:
    """Match the extraction convention used by the original UTExecutor."""
    in_block = False
    candidate_lines = []
    for raw_line in response.split("\n"):
        line = raw_line.strip()
        if line.startswith("```"):
            if in_block:
                break
            in_block = True
        elif in_block:
            candidate_lines.append(line[7:] if line.startswith("Assert") else line)
    return "\n".join(candidate_lines)


def replace_assert_equals(test_prefix: str, new_assertion: str) -> str:
    """Replace the first code-level assertEquals statement without tree-sitter.

    The scanner handles nested calls, strings, chars, and Java comments.  It also
    includes a qualifier such as ``Assert.`` in the replaced expression.
    """
    target_start = None
    index = 0
    state = "code"
    while index < len(test_prefix):
        char = test_prefix[index]
        following = test_prefix[index + 1] if index + 1 < len(test_prefix) else ""
        if state == "code":
            if char == '"':
                state = "string"
            elif char == "'":
                state = "char"
            elif char == "/" and following == "/":
                state = "line_comment"
                index += 1
            elif char == "/" and following == "*":
                state = "block_comment"
                index += 1
            elif test_prefix.startswith("assertEquals", index):
                before = test_prefix[index - 1] if index else ""
                after_index = index + len("assertEquals")
                after = test_prefix[after_index] if after_index < len(test_prefix) else ""
                if not (before.isalnum() or before in "_$") and not (after.isalnum() or after in "_$"):
                    cursor = after_index
                    while cursor < len(test_prefix) and test_prefix[cursor].isspace():
                        cursor += 1
                    if cursor < len(test_prefix) and test_prefix[cursor] == "(":
                        target_start = index
                        while target_start > 0 and (
                            test_prefix[target_start - 1].isalnum()
                            or test_prefix[target_start - 1] in "_$."
                        ):
                            target_start -= 1
                        open_parenthesis = cursor
                        break
        elif state in {"string", "char"}:
            if char == "\\":
                index += 1
            elif (state == "string" and char == '"') or (state == "char" and char == "'"):
                state = "code"
        elif state == "line_comment" and char == "\n":
            state = "code"
        elif state == "block_comment" and char == "*" and following == "/":
            state = "code"
            index += 1
        index += 1

    if target_start is None:
        return ""

    depth = 0
    state = "code"
    index = open_parenthesis
    target_end = None
    while index < len(test_prefix):
        char = test_prefix[index]
        following = test_prefix[index + 1] if index + 1 < len(test_prefix) else ""
        if state == "code":
            if char == '"':
                state = "string"
            elif char == "'":
                state = "char"
            elif char == "/" and following == "/":
                state = "line_comment"
                index += 1
            elif char == "/" and following == "*":
                state = "block_comment"
                index += 1
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    target_end = index + 1
                    while target_end < len(test_prefix) and test_prefix[target_end].isspace():
                        target_end += 1
                    if target_end < len(test_prefix) and test_prefix[target_end] == ";":
                        target_end += 1
                    break
        elif state in {"string", "char"}:
            if char == "\\":
                index += 1
            elif (state == "string" and char == '"') or (state == "char" and char == "'"):
                state = "code"
        elif state == "line_comment" and char == "\n":
            state = "code"
        elif state == "block_comment" and char == "*" and following == "/":
            state = "code"
            index += 1
        index += 1
    if target_end is None:
        return ""
    return test_prefix[:target_start] + new_assertion + test_prefix[target_end:]


def expand_candidates(
    input_path: Path, rows: list[dict[str, Any]], candidate_limit: int
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_samples: set[tuple[str, int]] = set()
    for input_line, row in enumerate(rows, 1):
        if "id" not in row:
            raise ValueError(f"{input_path}:{input_line}: missing id")
        row = restore_prediction(row)
        instance_id = int(row["id"])
        member = str(row.get("member", "unknown"))
        sample_key = (member, instance_id)
        if sample_key in seen_samples:
            raise ValueError(
                f"{input_path}:{input_line}: duplicate sample {sample_key}; "
                "packed responses/probs or separate input files are required"
            )
        seen_samples.add(sample_key)

        if isinstance(row.get("responses"), list):
            responses = row["responses"][:candidate_limit]
            raw_scores = row.get("probs")
            if raw_scores is not None and not isinstance(raw_scores, list):
                raise ValueError(f"{input_path}:{input_line}: probs must be a list")
            if isinstance(raw_scores, list) and len(raw_scores) < len(responses):
                raise ValueError(
                    f"{input_path}:{input_line}: {len(responses)} responses but only "
                    f"{len(raw_scores)} probabilities"
                )
            scores = raw_scores[: len(responses)] if isinstance(raw_scores, list) else [None] * len(responses)
        elif isinstance(row.get("response"), str):
            responses = [row["response"]]
            scores = [row.get("prob")]
        else:
            raise ValueError(f"{input_path}:{input_line}: missing response(s)")

        if not responses:
            raise ValueError(f"{input_path}:{input_line}: empty candidate pool")
        for candidate_index, (response, score) in enumerate(zip(responses, scores)):
            if not isinstance(response, str):
                raise ValueError(
                    f"{input_path}:{input_line}: response {candidate_index} is not a string"
                )
            response_hash = hashlib.sha256(response.encode("utf-8")).hexdigest()
            candidates.append(
                {
                    "source_file": str(input_path.resolve()),
                    "input_line": input_line,
                    "member": member,
                    "id": instance_id,
                    "candidate_index": candidate_index,
                    "candidate_pool_size": len(responses),
                    "score": normalize_score(score),
                    "response": response,
                    "response_sha256": response_hash,
                    "focal_method": row.get("focal_method", ""),
                    "expected_value": row["expected_value"],
                    "test_prefix": row.get("test_prefix"),
                }
            )
    return candidates


def assert_same_focal_method(candidate: dict[str, Any], comparison: dict[str, Any]) -> None:
    actual = candidate.get("focal_method")
    expected = comparison.get("focal_method")
    if not actual or not expected:
        return
    expected_hash = hashlib.md5(expected.encode("utf-8")).hexdigest()
    if actual != expected_hash and hashlib.md5(actual.encode("utf-8")).hexdigest() != expected_hash:
        raise ValueError(f"focal method mismatch for id {candidate['id']}")


def parse_path_remaps(values: list[str]) -> list[tuple[str, str]]:
    remaps = []
    for value in values:
        if "=" not in value:
            raise ValueError(f"invalid --path-remap {value!r}; expected OLD=NEW")
        old, new = value.split("=", 1)
        if not old:
            raise ValueError("--path-remap OLD must not be empty")
        remaps.append((old, new))
    return remaps


def resolve_test_file(
    raw_path: str, bug_id: str, version: str, d4j_base: Path, remaps: list[tuple[str, str]]
) -> Path:
    mapped = raw_path
    for old, new in remaps:
        mapped = mapped.replace(old, new, 1)
    raw = Path(mapped)
    parts = raw.parts
    for index in range(len(parts) - 1):
        if parts[index] == bug_id and parts[index + 1] in {"fixed", "buggy"}:
            return d4j_base / bug_id / version / Path(*parts[index + 2 :])
    if version == "fixed":
        return raw
    fixed_marker = f"{os.sep}fixed{os.sep}"
    if fixed_marker in mapped:
        return Path(mapped.replace(fixed_marker, f"{os.sep}buggy{os.sep}", 1))
    raise ValueError(f"cannot derive {version} test path from {raw_path}")


def build_test_class(
    candidate: dict[str, Any], comparison: dict[str, Any], test_prefixes: dict[int, str]
) -> tuple[str, str]:
    response = strip_unfinished_thinking(candidate["response"])
    assertion = extract_assertion(response)
    if not assertion:
        raise ValueError("no assertion found in response code block")
    test_prefix = candidate.get("test_prefix") or test_prefixes.get(candidate["id"]) or comparison.get("test_prefix")
    if not test_prefix:
        raise ValueError("test_prefix unavailable; pass --test-prefix-source if input omits it")

    expected_value = candidate.get("expected_value", "")
    if expected_value in BOOLEAN_EXPECTED_VALUES | NULLABLE_EXPECTED_VALUES:
        if "<AssertionPlaceHolder>" not in test_prefix:
            raise ValueError("boolean/null test_prefix lacks <AssertionPlaceHolder>")
        new_test_case = test_prefix.replace("<AssertionPlaceHolder>", assertion)
    else:
        new_test_case = replace_assert_equals(test_prefix, assertion)
    if not new_test_case:
        raise ValueError("could not replace the assertion in test_prefix")

    test_class = comparison.get("test_class")
    test_class_text = test_class.get("text") if isinstance(test_class, dict) else None
    parent_test_case = comparison.get("parent_test_case")
    if not test_class_text or not parent_test_case:
        raise ValueError("comparison entry lacks test_class.text or parent_test_case")
    if parent_test_case not in test_class_text:
        raise ValueError("parent_test_case not found in test_class.text")
    return test_class_text.replace(parent_test_case, new_test_case), assertion


def infer_test_selector(comparison: dict[str, Any]) -> str | None:
    test_class = comparison.get("test_class")
    text = test_class.get("text", "") if isinstance(test_class, dict) else ""
    class_name = test_class.get("name") if isinstance(test_class, dict) else None
    if not class_name:
        match = re.search(r"\bclass\s+([A-Za-z_$][\w$]*)", text)
        class_name = match.group(1) if match else None
    package_name = test_class.get("package_name") if isinstance(test_class, dict) else None
    if not package_name:
        match = re.search(r"^\s*package\s+([\w.]+)\s*;", text, re.MULTILINE)
        package_name = match.group(1) if match else ""
    method_text = comparison.get("parent_test_case", "")
    match = re.search(r"\b(?:void|public\s+void|protected\s+void)\s+([A-Za-z_$][\w$]*)\s*\(", method_text)
    method_name = match.group(1) if match else None
    if not class_name or not method_name:
        return None
    qualified_class = f"{package_name}.{class_name}" if package_name else class_name
    return f"{qualified_class}::{method_name}"


def run_process(command: list[str], cwd: Path, timeout: int) -> tuple[int | None, str, str, bool]:
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
        return process.returncode, stdout, stderr, False
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        stdout, stderr = process.communicate()
        return None, stdout, stderr, True


def execute_version(
    test_file: Path,
    checkout: Path,
    new_test_class: str,
    selector: str | None,
    full_suite: bool,
    timeout: int,
    log_tail_chars: int,
) -> dict[str, Any]:
    command = ["defects4j", "test"]
    if selector and not full_suite:
        command.extend(["-t", selector])
    started = time.monotonic()
    result: dict[str, Any] = {
        "status": "tool_error",
        "compiled": False,
        "passed": False,
        "assertion_failure": False,
        "returncode": None,
        "duration_seconds": None,
        "command": command,
    }
    original: bytes | None = None
    try:
        if not test_file.is_file():
            raise FileNotFoundError(f"test file not found: {test_file}")
        if not checkout.is_dir():
            raise FileNotFoundError(f"checkout not found: {checkout}")
        if not test_file.resolve().is_relative_to(checkout.resolve()):
            raise ValueError(f"Test file outside checkout: {test_file}")
        original = test_file.read_bytes()
        test_file.write_text(new_test_class, encoding="utf-8")
        returncode, stdout, stderr, timed_out = run_process(command, checkout, timeout)
        combined = f"{stdout}\n{stderr}"
        summary = re.search(r"Failing tests:\s*(\d+)", combined)
        failing_count = int(summary.group(1)) if summary else None
        compiled = returncode == 0 or failing_count is not None
        passed = compiled and failing_count == 0
        assertion_failure = False
        failing_tests = checkout / "failing_tests"
        if compiled and failing_count and failing_tests.is_file():
            assertion_failure = "Assertion" in failing_tests.read_text(encoding="utf-8", errors="replace")
        assertion_failure = assertion_failure or (
            bool(failing_count) and bool(re.search(r"(?:AssertionError|ComparisonFailure)", combined))
        )
        if timed_out:
            status = "timeout"
        elif passed:
            status = "passed"
        elif compiled:
            status = "test_failed"
        else:
            status = "compile_failed"
        result.update(
            {
                "status": status,
                "compiled": compiled,
                "passed": passed,
                "assertion_failure": assertion_failure,
                "returncode": returncode,
                "failing_test_count": failing_count,
                "stdout_tail": stdout[-log_tail_chars:] if log_tail_chars else "",
                "stderr_tail": stderr[-log_tail_chars:] if log_tail_chars else "",
            }
        )
    except Exception as exc:  # Preserve the remaining experiment and expose the exact failure.
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if original is not None:
            try:
                test_file.write_bytes(original)
            except Exception as exc:
                logger.critical(f"FAILED TO RESTORE {test_file}: {exc}")
                raise
        result["duration_seconds"] = round(time.monotonic() - started, 3)
    return result


def evaluate_candidate(
    candidate: dict[str, Any],
    comparison: dict[str, Any],
    test_prefixes: dict[int, str],
    d4j_base: Path,
    remaps: list[tuple[str, str]],
    valid_bug_ids: set[str],
    full_suite: bool,
    timeout: int,
    log_tail_chars: int,
    run_signature: str,
) -> dict[str, Any]:
    bug_id = str(comparison["bug_id"])
    record = {key: value for key, value in candidate.items() if key not in {"response", "focal_method", "test_prefix", "test_case", "expected_value"}}
    record["bug_id"] = bug_id
    record["run_signature"] = run_signature
    record["response_preview"] = candidate["response"][:200]
    try:
        assert_same_focal_method(candidate, comparison)
        new_test_class, assertion = build_test_class(candidate, comparison, test_prefixes)
        raw_test_file = comparison.get("test_file")
        if not raw_test_file:
            raise ValueError("comparison entry lacks test_file")
        fixed_file = resolve_test_file(raw_test_file, bug_id, "fixed", d4j_base, remaps)
        buggy_file = resolve_test_file(raw_test_file, bug_id, "buggy", d4j_base, remaps)
        selector = infer_test_selector(comparison)
        record.update(
            {
                "preparation_status": "ready",
                "generated_assertion": assertion,
                "test_selector": selector,
                "fixed_test_file": str(fixed_file),
                "buggy_test_file": str(buggy_file),
            }
        )
        fixed = execute_version(
            fixed_file,
            d4j_base / bug_id / "fixed",
            new_test_class,
            selector,
            full_suite,
            timeout,
            log_tail_chars,
        )
        buggy = execute_version(
            buggy_file,
            d4j_base / bug_id / "buggy",
            new_test_class,
            selector,
            full_suite,
            timeout,
            log_tail_chars,
        )
    except OSError:
        raise
    except Exception as exc:
        record.update(
            {
                "preparation_status": "failed",
                "preparation_error": f"{type(exc).__name__}: {exc}",
            }
        )
        fixed = {"status": "not_run", "compiled": False, "passed": False, "assertion_failure": False}
        buggy = {"status": "not_run", "compiled": False, "passed": False, "assertion_failure": False}

    detects_bug_raw = bool(fixed["passed"] and buggy["compiled"] and not buggy["passed"] and buggy["assertion_failure"])
    record["fixed"] = fixed
    record["buggy"] = buggy
    record["labels"] = {
        "compiled": bool(fixed["compiled"]),
        "passed": bool(fixed["passed"]),
        "detects_bug_raw": detects_bug_raw,
        "detects_bug": detects_bug_raw and bug_id in valid_bug_ids,
    }
    return record


def record_key(record: dict[str, Any]) -> tuple[str, int, int, str]:
    return (
        str(record["member"]),
        int(record["id"]),
        int(record["candidate_index"]),
        str(record["response_sha256"]),
    )


def load_completed(
    path: Path, source_file: str, run_signature: str
) -> dict[tuple[str, int, int, str], dict[str, Any]]:
    if not path.exists():
        return {}
    completed = {}
    for record in read_jsonl(path):
        if record.get("source_file") == source_file and record.get("run_signature") == run_signature:
            completed[record_key(record)] = record
    return completed


def safe_rate(numerator: float, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def selected_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(records)
    compile_count = sum(bool(row["labels"]["compiled"]) for row in records)
    pass_count = sum(bool(row["labels"]["passed"]) for row in records)
    detecting = [row for row in records if row["labels"]["detects_bug"]]
    detected_bugs = sorted({row["bug_id"] for row in detecting})
    return {
        "sample_count": count,
        "compile_count": compile_count,
        "compile_rate": safe_rate(compile_count, count),
        "pass_count": pass_count,
        "pass_rate": safe_rate(pass_count, count),
        "bug_detecting_sample_count": len(detecting),
        "bug_detection_rate": safe_rate(len(detecting), count),
        "detected_bug_count": len(detected_bugs),
        "detected_bugs": detected_bugs,
    }


def score_diagnostics(samples: dict[tuple[str, int], list[dict[str, Any]]]) -> dict[str, Any]:
    scored = [row for pool in samples.values() for row in pool if row.get("score") is not None]
    positives = [row for row in scored if row["labels"]["passed"]]
    negatives = [row for row in scored if not row["labels"]["passed"]]
    auc_numerator = 0.0
    for positive in positives:
        for negative in negatives:
            if positive["score"] > negative["score"]:
                auc_numerator += 1.0
            elif positive["score"] == negative["score"]:
                auc_numerator += 0.5
    roc_auc = (
        auc_numerator / (len(positives) * len(negatives))
        if positives and negatives
        else None
    )

    within_correct = 0.0
    within_pairs = 0
    informative_samples = 0
    for pool in samples.values():
        passing = [row for row in pool if row.get("score") is not None and row["labels"]["passed"]]
        failing = [row for row in pool if row.get("score") is not None and not row["labels"]["passed"]]
        if passing and failing:
            informative_samples += 1
        for positive in passing:
            for negative in failing:
                within_pairs += 1
                if positive["score"] > negative["score"]:
                    within_correct += 1.0
                elif positive["score"] == negative["score"]:
                    within_correct += 0.5
    return {
        "scored_candidate_count": len(scored),
        "positive_candidate_count": len(positives),
        "negative_candidate_count": len(negatives),
        "roc_auc_for_fixed_pass": roc_auc,
        "within_pool_informative_sample_count": informative_samples,
        "within_pool_pass_vs_fail_pair_count": within_pairs,
        "within_pool_pairwise_ranking_accuracy": (
            within_correct / within_pairs if within_pairs else None
        ),
    }


def summarize(records: list[dict[str, Any]], candidate_limit: int) -> dict[str, Any]:
    samples: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for row in records:
        samples[(str(row["member"]), int(row["id"]))].append(row)
    for pool in samples.values():
        pool.sort(key=lambda row: int(row["candidate_index"]))

    first = [pool[0] for pool in samples.values()]
    confidence = []
    confidence_missing = 0
    for pool in samples.values():
        scored = [row for row in pool if row.get("score") is not None]
        if scored:
            confidence.append(max(scored, key=lambda row: (row["score"], -row["candidate_index"])))
        elif len(pool) == 1:
            confidence.append(pool[0])
        else:
            confidence_missing += 1
    oracle_pass = [next((row for row in pool if row["labels"]["passed"]), pool[0]) for pool in samples.values()]
    oracle_compile = [next((row for row in pool if row["labels"]["compiled"]), pool[0]) for pool in samples.values()]
    oracle_bug = [next((row for row in pool if row["labels"]["detects_bug"]), pool[0]) for pool in samples.values()]

    sample_count = len(samples)
    expected_compile = sum(sum(row["labels"]["compiled"] for row in pool) / len(pool) for pool in samples.values())
    expected_pass = sum(sum(row["labels"]["passed"] for row in pool) / len(pool) for pool in samples.values())
    expected_detecting = sum(sum(row["labels"]["detects_bug"] for row in pool) / len(pool) for pool in samples.values())
    no_detection_probability: dict[str, float] = defaultdict(lambda: 1.0)
    for pool in samples.values():
        probability = sum(row["labels"]["detects_bug"] for row in pool) / len(pool)
        no_detection_probability[pool[0]["bug_id"]] *= 1.0 - probability
    expected_unique_bugs = sum(1.0 - probability for probability in no_detection_probability.values())

    preparation_failures = sum(row.get("preparation_status") != "ready" for row in records)
    execution_errors = sum(
        row[version].get("status") in {"tool_error", "timeout"}
        for row in records
        for version in ("fixed", "buggy")
    )
    pool_sizes = defaultdict(int)
    for pool in samples.values():
        pool_sizes[str(len(pool))] += 1

    oracle_pass_metrics = selected_metrics(oracle_pass)
    oracle_pass_metrics["compile_count"] = sum(row["labels"]["compiled"] for row in oracle_compile)
    oracle_pass_metrics["compile_rate"] = safe_rate(oracle_pass_metrics["compile_count"], sample_count)
    oracle_pass_metrics["bug_detecting_sample_count"] = sum(row["labels"]["detects_bug"] for row in oracle_bug)
    oracle_pass_metrics["bug_detection_rate"] = safe_rate(
        oracle_pass_metrics["bug_detecting_sample_count"], sample_count
    )
    oracle_bugs = sorted({row["bug_id"] for row in oracle_bug if row["labels"]["detects_bug"]})
    oracle_pass_metrics["detected_bug_count"] = len(oracle_bugs)
    oracle_pass_metrics["detected_bugs"] = oracle_bugs

    return {
        "candidate_limit": candidate_limit,
        "sample_count": sample_count,
        "candidate_count": len(records),
        "candidate_pool_size_distribution": dict(sorted(pool_sizes.items())),
        "preparation_failure_count": preparation_failures,
        "execution_error_or_timeout_count": execution_errors,
        "candidate_level": selected_metrics(records),
        "score_diagnostics": score_diagnostics(samples),
        "selectors": {
            "confidence_at_1": {
                **selected_metrics(confidence),
                "missing_score_sample_count": confidence_missing,
            },
            "first_at_1": selected_metrics(first),
            "random_at_1_expected": {
                "sample_count": sample_count,
                "expected_compile_count": expected_compile,
                "compile_rate": safe_rate(expected_compile, sample_count),
                "expected_pass_count": expected_pass,
                "pass_rate": safe_rate(expected_pass, sample_count),
                "expected_bug_detecting_sample_count": expected_detecting,
                "bug_detection_rate": safe_rate(expected_detecting, sample_count),
                "expected_detected_bug_count": expected_unique_bugs,
            },
            "oracle_at_k": oracle_pass_metrics,
        },
    }


def validate_inputs(
    candidates: list[dict[str, Any]], comparison: dict[int, dict[str, Any]], excluded: set[str]
) -> tuple[list[dict[str, Any]], int]:
    missing_ids = sorted({row["id"] for row in candidates if row["id"] not in comparison})
    if missing_ids:
        preview = ", ".join(map(str, missing_ids[:20]))
        raise ValueError(f"comparison file lacks {len(missing_ids)} ids: {preview}")
    kept = []
    excluded_samples = set()
    for row in candidates:
        bug_id = str(comparison[row["id"]].get("bug_id", ""))
        if not bug_id:
            raise ValueError(f"comparison entry {row['id']} lacks bug_id")
        if bug_id in excluded:
            excluded_samples.add((row["member"], row["id"]))
        else:
            kept.append(row)
    return kept, len(excluded_samples)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Execute every candidate on fixed/buggy Defects4J versions and calculate RQ3 probability-based reranking baselines."
    )
    parser.add_argument("--input", type=Path, required=True, help="Packed multi-response or single-response JSONL")
    parser.add_argument("--comparison-file", type=Path, required=True, help="Defects4J input metadata JSONL")
    parser.add_argument("--d4j-project-base", type=Path, required=True, help="Directory containing BUG_ID/fixed and BUG_ID/buggy")
    parser.add_argument("--output", type=Path, help="Per-candidate JSONL output")
    parser.add_argument("--summary-output", type=Path, help="Aggregate selector metrics JSON")
    parser.add_argument("--candidate-limit", type=int, default=5, help="Use the first K candidates (default: 5)")
    parser.add_argument("--workers", type=int, default=4, help="Parallel bug checkouts (default: 4)")
    parser.add_argument("--timeout", type=int, default=600, help="Seconds per defects4j invocation")
    parser.add_argument("--log-tail-chars", type=int, default=2000, help="Store this many stdout/stderr tail characters")
    parser.add_argument("--test-prefix-source", action="append", type=Path, default=[], help="Fallback JSONL containing id/test_prefix; repeatable")
    parser.add_argument("--path-remap", action="append", default=[], metavar="OLD=NEW", help="Remap paths stored in comparison metadata")
    parser.add_argument("--exclude-bug-id", action="append", default=[], help="Additional bug id to exclude")
    parser.add_argument("--no-default-exclusions", action="store_true", help="Do not exclude the five legacy-problematic bug ids")
    parser.add_argument("--all-bugs-for-detection", action="store_true", help="Do not apply the legacy valid-bug allowlist")
    parser.add_argument("--full-suite", action="store_true", help="Run full test suite instead of inferred target test")
    parser.add_argument("--no-resume", action="store_true", help="Ignore an existing candidate output (requires a new/empty path)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.INFO)
    for name, subdir in (("D4J_HOME", "framework/bin"), ("JAVA_HOME", "bin")):
        if os.getenv(name):
            os.environ["PATH"] = str(Path(os.environ[name]).resolve() / subdir) + os.pathsep + os.environ["PATH"]
    if not shutil.which("defects4j"):
        raise SystemExit("Set D4J_HOME or add defects4j to PATH")
    if not args.d4j_project_base.is_dir():
        raise SystemExit(f"Expected Defects4J checkouts under {args.d4j_project_base}")
    with (args.d4j_project_base / ".assertmate.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return execute(args)


def execute(args: argparse.Namespace) -> int:
    if args.candidate_limit <= 0 or args.workers <= 0 or args.timeout <= 0:
        raise ValueError("candidate-limit, workers, and timeout must be positive")
    input_path = args.input.resolve()
    dest = Path(__file__).resolve().parents[4] / "runs/supplementary_analysis/rq3_probability_based_reranking/candidates"
    output = (args.output or dest / f"{input_path.stem}-candidate-executions.jsonl").resolve()
    summary_output = (args.summary_output or output.with_suffix(".summary.json")).resolve()
    if args.no_resume and output.exists() and output.stat().st_size:
        raise ValueError(f"--no-resume requires a new or empty output path: {output}")

    comparison = load_comparison(args.comparison_file.resolve())
    test_prefixes = load_test_prefixes(path.resolve() for path in args.test_prefix_source)
    candidates = expand_candidates(input_path, read_jsonl(input_path), args.candidate_limit)
    excluded = set(args.exclude_bug_id)
    if not args.no_default_exclusions:
        excluded.update(DEFAULT_EXCLUDED_BUG_IDS)
    candidates, excluded_sample_count = validate_inputs(candidates, comparison, excluded)
    valid_bug_ids = (
        {str(row["bug_id"]) for row in comparison.values() if row.get("bug_id")}
        if args.all_bugs_for_detection
        else DEFAULT_VALID_BUG_IDS
    )
    remaps = parse_path_remaps(args.path_remap)
    run_config = {
        "input_sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
        "comparison_file": str(args.comparison_file.resolve()),
        "comparison_sha256": hashlib.sha256(args.comparison_file.read_bytes()).hexdigest(),
        "prefix_source_sha256": [hashlib.sha256(path.read_bytes()).hexdigest() for path in args.test_prefix_source],
        "candidate_limit": args.candidate_limit,
        "excluded_bug_ids": sorted(excluded),
        "d4j_project_base": str(args.d4j_project_base.resolve()),
        "path_remaps": remaps,
        "targeted_tests": not args.full_suite,
        "timeout": args.timeout,
        "bug_detection_scope": "all" if args.all_bugs_for_detection else "legacy_valid_bug_allowlist",
    }
    run_signature = hashlib.sha256(
        json.dumps(run_config, sort_keys=True).encode("utf-8")
    ).hexdigest()
    completed = {} if args.no_resume else load_completed(output, str(input_path), run_signature)
    if output.exists() and output.stat().st_size and not completed:
        raise ValueError(f"Output belongs to a different run, choose a new directory: {output}")
    pending = [row for row in candidates if record_key(row) not in completed]
    logger.info(
        f"{input_path.name}: {len(candidates)} candidates, {len(pending)} pending, "
        f"{len(completed)} resumable records, {excluded_sample_count} excluded samples"
    )

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for candidate in pending:
        groups[str(comparison[candidate["id"]]["bug_id"])].append(candidate)

    for bug_id in groups:
        for version in ("fixed", "buggy"):
            checkout = args.d4j_project_base / bug_id / version
            if not (checkout / ".defects4j.config").is_file():
                raise FileNotFoundError(f"Expected a Defects4J checkout at {checkout}")

    def evaluate_group(group: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            evaluate_candidate(
                candidate,
                comparison[candidate["id"]],
                test_prefixes,
                args.d4j_project_base.resolve(),
                remaps,
                valid_bug_ids,
                args.full_suite,
                args.timeout,
                args.log_tail_chars,
                run_signature,
            )
            for candidate in group
        ]

    output.parent.mkdir(parents=True, exist_ok=True)
    mode = "w" if args.no_resume else "a"
    with output.open(mode, encoding="utf-8") as writer:
        with ThreadPoolExecutor(max_workers=min(args.workers, max(1, len(groups)))) as executor:
            futures = {executor.submit(evaluate_group, group): bug_id for bug_id, group in groups.items()}
            for future in as_completed(futures):
                bug_id = futures[future]
                results = future.result()
                for record in results:
                    writer.write(json.dumps(record, ensure_ascii=False) + "\n")
                writer.flush()
                logger.info(f"finished {bug_id}: {len(results)} candidates")

    expected_keys = {record_key(row) for row in candidates}
    final_records = load_completed(output, str(input_path), run_signature)
    missing = expected_keys - final_records.keys()
    if missing:
        raise RuntimeError(f"output is missing {len(missing)} expected candidate records")
    records = [final_records[key] for key in expected_keys]
    summary = summarize(records, args.candidate_limit)
    summary.update(
        {
            "source_file": str(input_path),
            "candidate_output": str(output),
            "comparison_file": str(args.comparison_file.resolve()),
            "d4j_project_base": str(args.d4j_project_base.resolve()),
            "excluded_sample_count": excluded_sample_count,
            "excluded_bug_ids": sorted(excluded),
            "bug_detection_scope": "all" if args.all_bugs_for_detection else "legacy_valid_bug_allowlist",
            "targeted_tests": not args.full_suite,
            "run_signature": run_signature,
            "run_config": run_config,
        }
    )
    summary_output.parent.mkdir(parents=True, exist_ok=True)
    summary_output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    logger.info(f"candidate labels: {output}")
    logger.info(f"selector summary: {summary_output}")
    return int(summary["execution_error_or_timeout_count"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
