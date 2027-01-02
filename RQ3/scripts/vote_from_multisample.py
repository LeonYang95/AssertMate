"""Majority voting over the three actors' multi-sample outputs.

This is the multi-sample counterpart of
``scripts/RoundTableDiscussion_No_Judge.py``.  Instead of generating a new
first round, it reads the ``first_round_multiple_responses-*`` files produced
by one run directory, takes the top-1 sample (by log-probability) for each
actor, and applies the same majority vote.

Usage:

    python3 RQ3/scripts/vote_from_multisample.py \
        --output_base runs/RQ1/run_1

Output:

    <output_base>/voting_multiple-final-results.jsonl

The output schema matches the other verdict files: UTExecutor reads the
``response`` field and evaluates the assertion.
"""

import argparse
import json
import os
import sys
from collections import Counter

from rq3_data import ORACLE, ensure_output

sys.path.insert(0, str(ORACLE))

from utils.postprocessing import extract_assertion_from_response

CODE_BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

ACTORS = [
    ('Bob', 'first_round_multiple_responses-NaiveGenerator-results.jsonl'),
    ('Alice', 'first_round_multiple_responses-RAGGenerator-results.jsonl'),
    ('Charlie', 'first_round_multiple_responses-FourStepCoTGenerator-results.jsonl'),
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


def select_sample(record, mode='top1'):
    """Return one final response from a multi-sample record."""
    responses = record.get('responses') or []
    probs = record.get('probs') or []
    if not responses:
        # Fall back to the last reasoning message, if present.
        history = record.get('history') or []
        return history[-1].get('content', '') if history else ''

    if mode == 'first':
        return responses[0]

    if probs and len(probs) == len(responses):
        index = max(range(len(responses)), key=lambda i: probs[i])
    else:
        index = 0
    return responses[index]


def extract_assertion(text):
    if not text:
        return ''
    try:
        return extract_assertion_from_response(text, normalize=False)
    except TypeError:
        # Older versions of the helper do not accept normalize.
        return extract_assertion_from_response(text)


def main():
    parser = argparse.ArgumentParser(
        description="Majority-vote the three actors' multi-sample outputs.")
    parser.add_argument('--output_base', type=str, required=True,
                        help="Run directory containing first_round_multiple_responses-*.")
    parser.add_argument('--mode', choices=['top1', 'first'], default='top1',
                        help="Which sample to use per actor (default: top1 by log-probability).")
    parser.add_argument('--output_file', type=str, default='voting_multiple-final-results.jsonl',
                        help="Output filename inside output_base.")
    args = parser.parse_args()

    output_base = os.path.abspath(args.output_base)
    actor_records = {}
    for actor, filename in ACTORS:
        path = os.path.join(output_base, filename)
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
            statements = {
                actor: extract_assertion(select_sample(records[actor], args.mode))
                for actor, _ in ACTORS
            }
            confidences = {
                actor: (
                    (records[actor].get('probs') or [0])[
                        max(range(len(records[actor].get('responses') or [1])),
                            key=lambda i: (records[actor].get('probs') or [0])[i])
                    ] if records[actor].get('responses') and records[actor].get('probs')
                    else 0
                )
                for actor, _ in ACTORS
            }

            # Match the original member order (Naive, RAG, FourStep) for
            # deterministic tie-breaking.
            voting = Counter()
            for actor, _ in ACTORS:
                if statements[actor]:
                    voting[statements[actor]] += 1
            final_response = voting.most_common(1)[0][0] if voting else ''
            # Store the assertion in a fenced block: UTExecutor's extractor
            # only parses fenced code, and the bare form would be evaluated as
            # an empty assertion.
            if final_response.strip().startswith('assert'):
                final_response = '```java\n' + final_response.strip() + '\n```'

            record = {
                'id': instance_id,
                'focal_method': base.get('focal_method', ''),
                'test_prefix': base.get('test_prefix', ''),
                'statements': statements,
                'confidences': confidences,
                'response': final_response,
            }
            writer.write(json.dumps(record, ensure_ascii=False) + '\n')
            written += 1

    print(f'Wrote {written} records to {output_path}')


if __name__ == '__main__':
    main()
