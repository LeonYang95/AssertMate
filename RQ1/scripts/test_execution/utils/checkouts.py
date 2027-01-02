"""Resolve archived Java paths relative to the current Defects4J work trees."""
import json
import os
from pathlib import Path

UT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = (Path(os.environ["D4J_HOME"]) if os.getenv("D4J_HOME")
                else UT_ROOT.parents[2] / "runs")
PROJECTS = Path(os.getenv("D4J_PROJECTS", DEFAULT_ROOT / "d4j_projects")).expanduser().resolve()


def comparisons():
    rows = []
    with (UT_ROOT.parents[2] / "datasets/human_written_prefixes/evaluation/defects4j_inputs.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            item = json.loads(line)
            bug = item["bug_id"]
            for field in ("test_file", "source_file"):
                suffix = item[field].partition(f"/{bug}/fixed/")[2]
                if not suffix or Path(suffix).is_absolute() or ".." in Path(suffix).parts:
                    raise ValueError(f"Unexpected {field} for {bug}: {item[field]}")
                item[field] = str(PROJECTS / bug / "fixed" / suffix)
                if field == "test_file":
                    item["buggy_test_file"] = str(PROJECTS / bug / "buggy" / suffix)
            rows.append(item)
    return rows
