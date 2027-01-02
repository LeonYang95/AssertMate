import openai
from transformers import AutoTokenizer

openai.api_key = "EMPTY"
openai.base_url = "http://localhost:8000/v1/"

model = "deepseek-coder-7b-instruct"
prompt = "Once upon a time"
model_base = "/data/yanglin/Models/deepseek-coder-7b-instruct"
tokenizer = AutoTokenizer.from_pretrained(model_base)
prompt= tokenizer.apply_chat_template([{"role": "user", "content": "Hello! What is your name?"}],tokenize=False)

# create a completion
completion = openai.completions.create(model=model, prompt=prompt, max_tokens=64)
# print the completion
print(prompt + completion.choices[0].text)

# create a chat completion
completion = openai.chat.completions.create(
  model=model,
  messages=[{"role": "user", "content": "Hello! What is your name?"}]
)
# print the completion
print(completion.choices[0].message.content)