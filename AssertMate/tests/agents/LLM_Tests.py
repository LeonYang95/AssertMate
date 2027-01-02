import sys

sys.path.extend(['.','..'])
import os
import yaml
from dotmap import DotMap
from agents.base.llm import Judge, DeepSeek

code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))
with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
    config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))

judge = Judge(config)
opponent = DeepSeek(config)
messages = [{
    'role':'user',
    'content':'Good Morning!'
}]

print(judge.get_response(messages))
print(opponent.get_response(messages))