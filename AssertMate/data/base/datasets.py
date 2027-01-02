import pickle
from pathlib import Path


class Dataset:
    def __init__(self, dual_instances_file):
        self.dual_instances_file = Path(dual_instances_file).resolve()

    def load_retrieval_data(self, top_k=1):
        with self.dual_instances_file.open('rb') as reader:
            return pickle.load(reader)
