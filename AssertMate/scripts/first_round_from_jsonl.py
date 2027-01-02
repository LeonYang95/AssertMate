import argparse
import json
import os
import pickle
import random
import sys
import time
import types

import numpy as np
import yaml
from dotmap import DotMap
from loguru import logger
from tqdm import tqdm

sys.path.extend(['.', '..'])

from agents.Generator_Impls import NaiveGenerator, RAGGenerator, FourStepCoTGenerator
from agents.base.llm import DeepSeek
from utils.multi_processing_cache import load_cache
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))
from AssertMate.data.defects4j import restore_prediction


random.seed(888)


def load_jsonl(path, limit=None):
    records = []
    with open(path, 'r', encoding='utf-8') as reader:
        for line in reader:
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))
            if limit is not None and len(records) >= limit:
                break
    return records


def normalize_record(record, dataset='defects4j'):
    if 'focal_method' not in record or 'test_prefix' not in record:
        raise ValueError('Input JSONL must contain focal_method and test_prefix fields.')

    if 'id' in record and any(k in record for k in ('responses', 'response', 'history', 'unanimous_conclusion')):
        record = restore_prediction(record, dataset)

    return {
        'id': record.get('id', record.get('idx')),
        'focal_method': record.get('focal_method', ''),
        'test_prefix': record.get('test_prefix', ''),
        'retrieved_focal_method': record.get('retrieved_focal_method') or None,
        'retrieved_test_case': record.get('retrieved_test_case') or None,
        'expected_value': record.get('expected_value', ''),
        'actual_value': record.get('actual_value', ''),
        'focal_method_name': record.get('focal_method_name', ''),
        'focal_class_fields': record.get('focal_class_fields', []),
        'focal_class_methods': record.get('focal_class_methods', []),
        'test_class_fields': record.get('test_class_fields', []),
    }


def infer_expected_value_type(expected_value):
    if expected_value in ['assertTrue', 'assertFalse']:
        return 'boolean'
    return None


def analyze_prefix_prob(tokens, token_logprobs, response, prefix):
    prefix_idx = response.find(prefix)
    if prefix_idx == -1:
        prefix_idx = response.find('assert')
        start_offset = prefix_idx if prefix_idx != -1 else 0
    else:
        start_offset = prefix_idx + len(prefix)

    end_offset = response.find('```', start_offset)
    if end_offset == -1:
        end_offset = len(response)

    probs = []
    cur = 0
    for token, logprob in zip(tokens, token_logprobs):
        token = token or ''
        token_start = cur
        token_end = cur + len(token)
        cur = token_end
        if logprob is None:
            continue
        if token_end > start_offset and token_start < end_offset:
            probs.append(logprob)

    if len(probs) == 0:
        return 0.0
    return float(np.round(np.exp(np.average(np.asarray(probs))) * 100, 2))


def extract_chat_logprobs(choice):
    if not getattr(choice, 'logprobs', None) or not getattr(choice.logprobs, 'content', None):
        return [], []

    tokens = []
    token_logprobs = []
    for item in choice.logprobs.content:
        token = getattr(item, 'token', None)
        logprob = getattr(item, 'logprob', None)
        if token is None and isinstance(item, dict):
            token = item.get('token')
            logprob = item.get('logprob')
        tokens.append(token or '')
        token_logprobs.append(logprob)
    return tokens, token_logprobs


def attach_jsonl_multiple_response_method(model, num_responses):
    def get_multiple_responses_with_prefix(self, messages, prefix='```java\nassertEquals(', best_of=10):
        local_messages = pickle.loads(pickle.dumps(messages))
        local_messages.append({
            'role': 'user',
            'content': (
                'Please provide multiple candidate answers. '
                f'Each answer must start exactly with:\n{prefix}'
            )
        })
        completion = self.client.chat.completions.create(
            model=self.model,
            messages=local_messages,
            temperature=1.0,
            max_tokens=self.max_tokens,
            stop=self.eos,
            logprobs=True,
            n=num_responses,
        )

        responses = []
        probs = []
        for choice in completion.choices:
            response = choice.message.content or ''
            tokens, token_logprobs = extract_chat_logprobs(choice)
            responses.append(response)
            probs.append(analyze_prefix_prob(tokens, token_logprobs, response, prefix))
        return responses, probs

    model.get_multiple_responses_with_prefix = types.MethodType(
        get_multiple_responses_with_prefix, model)


def generate(member, record, cache):
    expected_value = record['expected_value']
    expected_value_type = infer_expected_value_type(expected_value)
    common_kwargs = {
        'focal_method_name': record['focal_method_name'],
        'focal_method': record['focal_method'],
        'focal_class_fields': record['focal_class_fields'],
        'focal_class_methods': record['focal_class_methods'],
        'test_class_fields': record['test_class_fields'],
        'test_prefix': record['test_prefix'],
        'retrieved_test_case': record['retrieved_test_case'],
        'retrieved_focal_method': record['retrieved_focal_method'],
        'cot_cache': cache,
        'expected_value_type': expected_value_type,
        'actual_value': record['actual_value'],
        'prefix': False,
    }

    if expected_value in ['assertTrue', 'assertFalse']:
        return member.generate_assertBoolean(**common_kwargs)
    if expected_value in ['assertNull', 'assertNotNull']:
        return member.generate_assertNullValue(**common_kwargs)
    return member.generate_assertEquals(**common_kwargs)


def generate_multiple(member, record, cache):
    expected_value = record['expected_value']
    expected_value_type = infer_expected_value_type(expected_value)
    common_kwargs = {
        'focal_method_name': record['focal_method_name'],
        'focal_method': record['focal_method'],
        'focal_class_fields': record['focal_class_fields'],
        'focal_class_methods': record['focal_class_methods'],
        'test_class_fields': record['test_class_fields'],
        'test_prefix': record['test_prefix'],
        'retrieved_test_case': record['retrieved_test_case'],
        'retrieved_focal_method': record['retrieved_focal_method'],
        'cot_cache': cache,
        'expected_value_type': expected_value_type,
        'actual_value': record['actual_value'],
        'prefix': False,
    }

    if expected_value in ['assertTrue', 'assertFalse']:
        return member.generate_assertBoolean_multiple(**common_kwargs)
    if expected_value in ['assertNull', 'assertNotNull']:
        return member.generate_assertNullValue_multiple(**common_kwargs)
    return member.generate_assertEquals_multiple(**common_kwargs)


def run(input_file, output_dir, config_file, limit=None, multiple=False, num_responses=10, dataset='defects4j'):
    code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../'))
    with open(config_file, 'r', encoding='utf-8') as reader:
        config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))

    model = DeepSeek(config)
    model.best_of = num_responses
    if multiple:
        attach_jsonl_multiple_response_method(model, num_responses)
    cache = load_cache(code_base)
    records = [normalize_record(record, dataset) for record in load_jsonl(input_file, limit=limit)]
    os.makedirs(output_dir, exist_ok=True)
    logger.info(f'Loaded {len(records)} records from {input_file}.')

    members = [
        NaiveGenerator(model),
        RAGGenerator(model),
        FourStepCoTGenerator(model),
    ]

    for member in members:
        member_id = member.__class__.__name__
        if multiple:
            filename = f'first_round_multiple_responses-{member_id}-results.jsonl'
        else:
            filename = f'first_round_speak_up-{member_id}-results.jsonl'
        output_file = os.path.join(output_dir, filename)
        with open(output_file, 'w', encoding='utf-8') as writer:
            for record in tqdm(records, desc=f'{member_id} is speaking up'):
                member.clear_history()
                start = time.time()
                if multiple:
                    responses, probs = generate_multiple(member, record, cache)
                    result = {
                        'member': member_id,
                        'id': record['id'],
                        'focal_method': record['focal_method'],
                        'test_prefix': record['test_prefix'],
                        'retrieved_focal_method': record['retrieved_focal_method'] or '',
                        'retrieved_test_case': record['retrieved_test_case'] or '',
                        'history': pickle.loads(pickle.dumps(member.history)),
                        'responses': responses,
                        'probs': probs,
                        'duration': round(time.time() - start, 4),
                    }
                else:
                    response = generate(member, record, cache)
                    result = {
                    'member': member_id,
                    'id': record['id'],
                    'focal_method': record['focal_method'],
                    'test_prefix': record['test_prefix'],
                    'retrieved_focal_method': record['retrieved_focal_method'] or '',
                    'retrieved_test_case': record['retrieved_test_case'] or '',
                    'response': response,
                    'history': pickle.loads(pickle.dumps(member.history)),
                    }
                writer.write(json.dumps(result, ensure_ascii=False) + '\n')
        logger.info(f'Wrote {output_file}.')


def parse_args():
    code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../'))
    parser = argparse.ArgumentParser(
        description='Run first-round AssertMate agents from an existing JSONL file.')
    parser.add_argument(
        '--input-file',
        required=True,
        help='Existing JSONL containing at least focal_method and test_prefix.')
    parser.add_argument(
        '--output-dir',
        default=os.path.join(code_base, '../RQ1/results/from_jsonl_first_round'),
        help='Directory for first-round agent outputs.')
    parser.add_argument(
        '--config-file',
        default=os.path.join(code_base, 'config/basic_config.yaml'),
        help='Path to basic_config.yaml.')
    parser.add_argument(
        '--limit',
        type=int,
        default=None,
        help='Optional limit for a smoke test.')
    parser.add_argument(
        '--multiple',
        action='store_true',
        help='Generate multiple responses per instance and save responses/probs/duration.')
    parser.add_argument(
        '--num-responses',
        type=int,
        default=10,
        help='Number of responses per instance in --multiple mode.')
    parser.add_argument('--dataset', choices=('defects4j', 'defects4j_integration'), default='defects4j')
    return parser.parse_args()


if __name__ == '__main__':
    args = parse_args()
    run(
        input_file=args.input_file,
        output_dir=args.output_dir,
        config_file=args.config_file,
        limit=args.limit,
        multiple=args.multiple,
        num_responses=args.num_responses,
        dataset=args.dataset,
    )
