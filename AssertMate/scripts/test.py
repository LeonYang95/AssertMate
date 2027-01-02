import sys
import os
sys.path.extend([os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))])

from agents.base.llm import DeepSeek
# 后面正常的代码...
from dotmap import DotMap
import yaml
from agents.base.llm import DeepSeek

# 1. 加载你的 yaml 配置
with open('config/basic_config.yaml', 'r', encoding='utf-8') as f:
    config = DotMap(yaml.load(f, Loader=yaml.FullLoader))

# 2. 实例化你贴出来的 DeepSeek 类
model = DeepSeek(config)

# 3. 调用它真实的成员方法 get_response
response = model.get_response("Hello! Please write a simple Java assertEquals statement.")
print("--- DeepSeek 类调用成功 ---")
print(response)