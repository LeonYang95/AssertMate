from dotmap import DotMap

from .datasets import Dataset
from ..defects4j import Defects4J, Integration_Defects4J


def dataset_factory(config: DotMap, dataset: str) -> Dataset | None:
    if dataset.lower() == 'defects4j':
        return Defects4J(config)
    if dataset.lower() == 'defects4j_integration':
        return Integration_Defects4J(config)
    return None
