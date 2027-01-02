"""Majority voting over the three actors' single-sample speak-up outputs.

This is the RQ3 ``Voting`` variant: it uses the same first-round speak-up
outputs as CGA/RAGA/CoTA (``first_round_speak_up-*``), extracts each actor's
final assertion, and takes the majority vote.  No LLM calls are made.

Contrast with ``vote_from_multisample.py``, which feeds the top-1 log-prob
sample from the 10-sample reranked outputs; that injects an extra sampling +
selection step and is not the same aggregation as the single-agent arms.

Usage:
    python3 RQ3/scripts/vote_from_speak_up.py \
        --output_base runs/RQ3/run_1

Output:
    <output_base>/voting_speak_up-final-results.jsonl
"""

import argparse
import json
import os
import sys
from collections import Counter

from rq3_data import ORACLE, RUNS, STEMS, ensure_output, populations, run_dir

sys.path.insert(0, str(ORACLE))

# Same actor order as the original round-table pipeline (Naive, RAG, CoT),
# which fixes the tie-breaking order.
ACTORS = [
    ('Bob', 'NaiveGenerator'),
    ('Alice', 'RAGGenerator'),
    ('Charlie', 'FourStepCoTGenerator'),
]


def load_jsonl_by_id(path):
    records = {}
    with open(path, 'r', encoding='utf-8') as reader:
        for line in reader:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            if record["id"] in records:
                raise ValueError(f"Duplicate ID {record['id']} in {path}")
            records[record['id']] = record
    return records


def extract_assertion(record):
    from utils.postprocessing import extract_assertion_from_response
    history = record.get('history') or []
    if not history:
        return ''
    content = history[-1].get('content', '') or ''
    try:
        return extract_assertion_from_response(content, normalize=False)
    except TypeError:
        return extract_assertion_from_response(content)


def vote(statements, order):
    votes = Counter(statements[actor] for actor in order if statements[actor])
    answer = votes.most_common(1)[0][0] if votes else ''
    if answer.strip().startswith('assert'):
        answer = '```java\n' + answer.strip() + '\n```'
    tied = len(votes) > 1 and len(set(votes.values())) == 1
    return answer, tied


def verify(results):
    totals = Counter()
    order = [name for name, _ in ACTORS]
    for i in RUNS:
        path = run_dir("Voting", i, results) / (STEMS["Voting"] + ".jsonl")
        records = load_jsonl_by_id(path)
        if records.keys() != populations()[0]:
            raise ValueError(f"{path}: unexpected prediction IDs")
        for uid, record in records.items():
            response, tied = vote(record["statements"], order)
            if response != record["response"]:
                raise ValueError(f"{path}: vote differs for ID {uid}")
            totals["verified"] += 1
            totals["ties"] += tied
            totals["empty"] += not response
            reverse, _ = vote(record["statements"], reversed(order))
            totals["changed_with_reverse_order"] += reverse != response
    print(" ".join(f"{name}={value}" for name, value in totals.items()))


def main():
    parser = argparse.ArgumentParser(
        description="Majority-vote the three actors' single-sample speak-up outputs.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--verify', action='store_true', help="Replay the five runs from parsed statements")
    parser.add_argument('--results', help="Use fresh run_N directories with --verify")
    mode.add_argument('--output_base', type=str,
                        help="Run directory containing first_round_speak_up-*.")
    parser.add_argument('--output_file', type=str,
                        default='voting_speak_up-final-results.jsonl',
                        help="Output filename inside output_base.")
    args = parser.parse_args()

    if args.verify:
        try:
            verify(args.results)
        except (KeyError, ValueError, OSError) as exc:
            parser.error(str(exc))
        return
    if args.results:
        parser.error("--results requires --verify")
    output_base = os.path.abspath(args.output_base)
    actor_records = {}
    for actor, generator in ACTORS:
        path = os.path.join(
            output_base, f'first_round_speak_up-{generator}-results.jsonl')
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        actor_records[actor] = load_jsonl_by_id(path)

    common_ids = set(actor_records[ACTORS[0][0]])
    for actor, _ in ACTORS[1:]:
        if common_ids != set(actor_records[actor]):
            raise ValueError(f"Actor IDs differ for {actor}")
    if not common_ids:
        raise RuntimeError('No common instance ids across the three actor files.')

    output_path = ensure_output(os.path.join(output_base, args.output_file))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with open(output_path, 'w', encoding='utf-8') as writer:
        for instance_id in sorted(common_ids):
            records = {actor: actor_records[actor][instance_id] for actor, _ in ACTORS}
            base = records['Bob']
            statements = {actor: extract_assertion(records[actor]) for actor, _ in ACTORS}

            final_response, _ = vote(statements, [actor for actor, _ in ACTORS])

            record = {
                'id': instance_id,
                'focal_method': base.get('focal_method', ''),
                'test_prefix': base.get('test_prefix', ''),
                'statements': statements,
                'response': final_response,
            }
            writer.write(json.dumps(record, ensure_ascii=False) + '\n')
            written += 1

    print(f'Wrote {written} records to {output_path}')


if __name__ == '__main__':
    main()