import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--input", required=True)
parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parents[3] / "runs/RQ2/llm_integration")
args = parser.parse_args()

fm = set()
bugs = set()
with open(args.input, 'r', encoding='utf-8') as reader:
    for line in reader.readlines():
        obj = json.loads(line)
        fm.add((obj['bug_id'],obj['focal_method_signature']))
        bugs.add(obj['bug_id'])
print(len(fm))
print(len(bugs))
output = args.output_dir / 'fm_signatures.txt'
output.parent.mkdir(parents=True, exist_ok=True)
with output.open('w', encoding='utf-8') as writer:
    writer.write('\n'.join(list([' '.join(f) for f in fm])))

