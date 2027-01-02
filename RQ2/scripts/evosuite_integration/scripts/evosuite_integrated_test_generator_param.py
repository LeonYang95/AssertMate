"""Inject saved baseline or AssertMate predictions into local EvoSuite test suites."""

import argparse
import json
import re
import shutil
import sys
import tarfile
from collections import Counter
from pathlib import Path

import tree_sitter_java as ts_java
from tree_sitter import Parser, Language
from tqdm import tqdm

BASE = Path(__file__).resolve().parents[1]
RQ2 = BASE.parents[1]
RAW_ROOT = RQ2 / 'results/rq2_evosuite_baselines/evosuite_outputs'
SIMPLE = ('editas', 'retrigen', 'togll', 'togll-dn')
CHAT = ('chatassert', 'chatassert-dc7b')
sys.path.insert(0, str(BASE))
from utils.StaticAnalyzer import parseMethods
sys.path.insert(0, str(RQ2.parent))
from AssertMate.data.defects4j import restore_prediction

language = Language(ts_java.language())
parser = Parser(language)


def normalize_junit_assertion(code):
    string_pattern = r'"(?:\\.|[^"\\])*"'
    string_pattern += r"|'(?:\\.|[^'\\])*'"
    tokens = re.split(f'({string_pattern})', code)
    new_tokens = []
    for token in tokens:
        if re.fullmatch(string_pattern, token):
            new_tokens.append(token)
        else:
            new_tokens.append(re.sub(r'\s+', '', token))
    return ''.join(new_tokens)


def extract_assertion_from_response(llm_response: str, normalize=True) -> str:
    if llm_response == '':
        return ''
    lines = llm_response.split('\n')
    code_lines = []
    in_code_block = False
    for line in lines:
        if line.startswith('```'):
            if in_code_block:
                in_code_block = False
                break
            else:
                in_code_block = True
        elif in_code_block:
            code_lines.append(line)
    if in_code_block:
        return ''
    if len(code_lines) == 1:
        return normalize_junit_assertion(code_lines[0].strip()) if normalize else code_lines[0].strip()
    code = '\n'.join(code_lines)
    cls_str = 'public class ABC { ' + code + ' }'
    assertions = []
    tree = parser.parse(bytes(cls_str, 'utf-8'))
    if tree.root_node.has_error:
        cls_str = 'public class ABC { public void test() { ' + code + ' } }'
        tree = parser.parse(bytes(cls_str, 'utf-8'))
        if tree.root_node.has_error:
            return ''
    query = language.query("(expression_statement) @exp")
    if hasattr(query, 'captures'):
        groups = query.captures(tree.root_node)
    else:
        from tree_sitter import QueryCursor
        groups = QueryCursor(query).captures(tree.root_node)
    for key, group in groups.items():
        child = min(group, key=lambda node: node.start_byte)
        if (child.children[0].type == 'method_invocation' and
                child.children[0].child_by_field_name('name').text.decode('utf-8').startswith('assert')):
            assertions.append(child.text.decode('utf-8'))
    if normalize:
        return normalize_junit_assertion(assertions[0]) if assertions else ''
    return assertions[0] if assertions else ''


def load_jsonl(path):
    records = []
    with open(path, 'r', encoding='utf-8') as reader:
        for line in reader:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records



def replace_assertion(method, response, simple_inputs, idx):
    if method in SIMPLE:
        if method == 'editas':
            assertion = response['result'] + ';'
        elif method == 'retrigen':
            assertion = response['prediction'] + ';'
        else:
            assertion = response['response']
        test = simple_inputs[idx]['test_prefix']
        marker = '<Assertion_Placeholder>'
    else:
        response = restore_prediction(response, 'defects4j_integration')
        assertion = extract_assertion_from_response(response['response'], False)
        test = response['test_prefix']
        if method in CHAT:
            marker = '<Assertion_PlaceHolder>'
        elif 'assert' in response['expected_value']:
            marker = '<AssertionPlaceHolder>'
        else:
            marker = next((line.strip() for line in test.splitlines() if '<expected_value>' in line), None)
    if not assertion:
        return None
    if not marker or marker not in test:
        raise ValueError(f'No assertion placeholder for {method} prediction {idx}')
    return test.replace(marker, assertion)


def local_path(record):
    # Only the suffix under evosuite_outputs belongs to the unpacked dataset.
    bug = record['bug_id']
    raw = record['test_file'].split('evosuite_outputs/', 1)
    if len(raw) != 2 or not re.fullmatch(r'[A-Za-z]+_[0-9]+', bug):
        raise ValueError(f'Invalid EvoSuite path for {bug}')
    rel = Path(raw[1])
    if (len(rel.parts) < 4 or rel.parts[:2] != (bug, 'evosuite-tests')
            or '..' in rel.parts or rel.suffix != '.java'):
        raise ValueError(f'Invalid EvoSuite test path: {rel}')
    scaffold = rel.with_name(rel.stem + '_scaffolding.java')
    for path in (RAW_ROOT / rel, RAW_ROOT / scaffold):
        if not path.resolve().is_relative_to(RAW_ROOT.resolve()) or not path.is_file():
            raise FileNotFoundError(path)
    return rel, scaffold


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--method', choices=('assertmate', 'original', *SIMPLE, *CHAT), default='assertmate')
    parser.add_argument('--input', type=Path, default=RQ2.parent / 'datasets/evosuite_prefixes/evosuite_generation_normal_inputs.jsonl')
    parser.add_argument('--responses', type=Path, required=True)
    parser.add_argument('--output_dir', type=Path, required=True)
    parser.add_argument('--suite_dir', type=Path, required=True)
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--bug_ids', default='')
    args = parser.parse_args()

    inputs = load_jsonl(args.input)
    if args.method == 'editas':
        responses = json.loads(args.responses.read_text(encoding='utf-8'))
    else:
        responses = load_jsonl(args.responses)
    simple_inputs = []
    if args.method in SIMPLE:
        simple_inputs = load_jsonl(RQ2 / 'results/rq2_evosuite_baselines/evosuite_generation_normal_inputs_simple.jsonl')
        if len(simple_inputs) != len(inputs):
            raise ValueError('EvoSuite input lengths disagree')
    keep = {b.strip() for b in args.bug_ids.split(',') if b.strip()}
    selected = []
    for response in responses:
        idx = int(response['id'])
        if not 0 <= idx < len(inputs):
            raise ValueError(f'Prediction ID {idx} out of range')
        record = inputs[idx]
        if keep and record['bug_id'] not in keep:
            continue
        if 'focal_method' in response and response['focal_method'] != record['focal_method']:
            raise ValueError(f'Prediction ID {idx} has a different focal method')
        selected.append((idx, response, *local_path(record)))
        if args.limit and len(selected) == args.limit:
            break
    if not selected:
        raise ValueError('No predictions match the selected bugs')
    for folder in (args.output_dir, args.suite_dir):
        if folder.resolve().is_relative_to(RQ2) or folder.exists():
            raise ValueError(f'Choose a new output directory outside RQ2/: {folder}')
    args.output_dir.mkdir(parents=True)
    args.suite_dir.mkdir(parents=True)
    counter = Counter()
    written = 0
    for idx, response, rel, scaffold in tqdm(selected, desc=args.method):
        record = inputs[idx]
        bug = record['bug_id']
        # Legacy single-run methods number predictions from 2, even before filtering.
        if args.method != 'assertmate':
            counter[bug] += 1
        test = replace_assertion(args.method, response, simple_inputs, idx)
        if not test:
            continue
        if args.method == 'assertmate':
            counter[bug] += 1
        number = counter[bug] + (args.method != 'assertmate')
        java = record['test_class']['text']
        target = record['parent_test_case']
        for method in parseMethods(java, '@Test'):
            if method['method_text'] != target:
                java = java.replace(method['method_text'], '')
        if target not in java:
            raise ValueError(f'Target method not found for ID {idx}')
        output = args.output_dir / rel
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(java.replace(target, test), encoding='utf-8')
        shutil.copyfile(RAW_ROOT / scaffold, args.output_dir / scaffold)
        suite = args.suite_dir / f"{bug.replace('_', '-')}f-evosuite.{number}.tar.bz2"
        package = args.output_dir.joinpath(*rel.parts[:3])
        with tarfile.open(suite, 'x:bz2') as tar:
            tar.add(package, arcname=package.name)
        written += 1
    if not written:
        raise ValueError('No assertions were extracted')
    print(f'Written {written} integrated suites, skipped {len(selected) - written}.')


if __name__ == '__main__':
    main()
