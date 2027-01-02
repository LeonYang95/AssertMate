import sys
from functools import lru_cache
from pathlib import Path

from .base.datasets import Dataset

DATA_DIR = Path(__file__).resolve().parent
ROOT = DATA_DIR.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class Defects4J(Dataset):
    def __init__(self, config):
        super().__init__(DATA_DIR / config.defects4j.dual_instances)


class Integration_Defects4J(Dataset):
    def __init__(self, config):
        super().__init__(ROOT / 'datasets/dual_instances_d4j_integrated.pkl')


@lru_cache(maxsize=2)
def _prediction_inputs(dataset):
    if dataset == 'defects4j':
        source = Dataset(ROOT / 'datasets/dual_instances.pkl')
    elif dataset == 'defects4j_integration':
        source = Integration_Defects4J(None)
    else:
        raise ValueError(f'Unknown dataset: {dataset}')
    inputs = {}
    for _, (instance, expected_value, _, _) in source.load_retrieval_data():
        instance_id = int(instance.id)
        if instance_id in inputs:
            raise ValueError(f'Duplicate ID {instance_id} in {source.dual_instances_file}')
        inputs[instance_id] = expected_value
    return inputs


def restore_prediction(record, dataset='defects4j'):
    if 'expected_value' in record:
        return record
    instance_id = int(record['id'])
    try:
        expected_value = _prediction_inputs(dataset)[instance_id]
    except KeyError as exc:
        raise ValueError(f'Unknown prediction ID {instance_id} for {dataset}') from exc
    return {**record, 'expected_value': expected_value}
