import pickle
from transformers import AutoTokenizer
from loguru import logger
import openai

class DeepSeek():
    def __init__(self, config):
        try:
            self.api_key = config['llm']['key']
            self.base_url = config['llm']['api']
            self.temperature = config['llm']['temperature']
            self.top_p = config['llm']['top_p']
            self.max_tokens = config['llm']['max_tokens']
            self.model = config['llm']['model']
            self.tokenizer = AutoTokenizer.from_pretrained(config['llm']['ckpt'])
            self.client = openai.OpenAI(api_key=self.api_key, base_url=self.base_url)
        except Exception:
            logger.error("Error loading configuration: llm.key or llm.api, please check the configuration file.")
            exit(-1)


    def get_response(self, messages):
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                # stream=False,
                temperature=self.temperature,
                # top_p=self.top_p,
                max_tokens=self.max_tokens,
                stop='<|EOT|>'
            )
        except openai.APIError:
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    # stream=False,
                    temperature=self.temperature,
                    # top_p=self.top_p,
                    max_tokens=self.max_tokens,
                    stop='<|EOT|>'
                )
            except openai.APIError:
                return ''
        return response.choices[0].message.content

    def get_response_with_prefix(self, messages, prefix='```java\nassertEquals('):
        new_message = pickle.loads(pickle.dumps(messages))
        prompt = self.tokenizer.apply_chat_template(
            new_message, tokenize=False)
        prompt += prefix
        completion = self.client.completions.create(
            model=self.model, prompt=prompt, max_tokens=4096, stop='```')
        return prefix + completion.choices[0].text
