import os
import sys
import openai
import numpy as np
from openai import OpenAI
from loguru import logger
from transformers import AutoTokenizer
from abc import abstractmethod, ABC
import requests
import pickle
sys.path.extend(['.', '..'])

from utils.postprocessing import extract_assertion_from_response

class LLM(ABC):
    @abstractmethod
    def get_response(self, messages) -> str:
        pass

    @abstractmethod
    def fim_response(self, prompt, suffix, max_tokens=4096) -> str:
        pass

    @abstractmethod
    def get_response_with_prefix(self, messages, prefix) -> str:
        pass

    @abstractmethod
    def get_multiple_responses_with_prefix(self, messages, prefix):
        pass


class DeepSeek(LLM):
    def __init__(self, config):
        super().__init__()
        settings = config.deepseek
        tokenizer = os.environ.get("ASSERTMATE_TOKENIZER", settings.checkpoint_home)
        self.tokenizer = AutoTokenizer.from_pretrained(tokenizer)
        self.api_key = os.environ.get("ASSERTMATE_API_KEY", settings.key)
        self.base_url = os.environ.get("ASSERTMATE_BASE_URL", settings.api)
        self.model = os.environ.get("ASSERTMATE_MODEL", settings.model)
        self.temperature = settings.temperature
        self.top_p = settings.top_p
        self.max_tokens = settings.max_tokens
        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        self.eos = settings.eos
        self.assistant_response_header = settings.response_header
        self.seed = settings.get('seed', None)

    def get_response(self, messages):
        kwargs = dict(
            model=self.model,
            messages=messages,
            # stream=False,
            temperature=self.temperature,
            # top_p=self.top_p,
            max_tokens=self.max_tokens,
            stop=self.eos
        )
        if self.seed is not None:
            kwargs['seed'] = self.seed
        try:
            response = self.client.chat.completions.create(**kwargs)
        except openai.APIError:
            response = self.client.chat.completions.create(**kwargs)
        return response.choices[0].message.content

    def get_response_with_prefix(self, messages, prefix='```java\nassertEquals('):
        new_message = pickle.loads(pickle.dumps(messages))
        # fim_url = self.base_url + '/beta'
        fim_url = self.base_url
        # extend_client = OpenAI(api_key=self.api_key, base_url=fim_url)
        prompt = self.tokenizer.apply_chat_template(
            new_message, tokenize=False)
        prompt += self.assistant_response_header + prefix
        prompt_len = len(self.tokenizer.tokenize(prompt))
        kwargs = dict(model=self.model, prompt=prompt, max_tokens=4096, stop=self.eos)
        if self.seed is not None:
            kwargs['seed'] = self.seed
        completion = self.client.completions.create(**kwargs)
        return prefix + completion.choices[0].text
        # return self.get_response_with_confidence(messages, prefix)

    def fim_response(self, prompt, suffix, max_tokens=4096):
        fim_url = self.base_url + '/beta'
        fim_client = OpenAI(api_key=self.api_key, base_url=fim_url)
        response = fim_client.completions.create(
            model="deepseek-chat",
            prompt=prompt,
            suffix=suffix,
            max_tokens=max_tokens
        )
        return response.choices[0].text

    def get_multiple_responses_with_prefix(self, messages, prefix='```java\nassertEquals(', best_of=10):
        try:
            new_message = pickle.loads(pickle.dumps(messages))
            fim_url = self.base_url
            prompt = self.tokenizer.apply_chat_template(
                new_message, tokenize=False)
            prompt += self.assistant_response_header + prefix
            prompt_len = len(self.tokenizer.tokenize(prompt))
            kwargs = dict(
                model=self.model, prompt=prompt, max_tokens=1024,
                temperature=1.0,
                stop=self.eos,
                logprobs=1,
                n=best_of,
            )
            if self.seed is not None:
                kwargs['seed'] = self.seed
            completion = self.client.completions.create(**kwargs)
            choices = [completion.choices[i].text for i in range(best_of)]
            probs = [self.analyze_prob(
                choice.logprobs.tokens, choice.logprobs.token_logprobs) for choice in completion.choices]
            responses = [prefix + choice for choice in choices]
            return responses, probs
        except openai.BadRequestError as e:
            raise RuntimeError("Multi-sample inference failed") from e

    def analyze_prob(self, tokens, token_logprobs):
        probs = []
        for token, prob in zip(tokens, token_logprobs):
            if token == '```':
                break
            probs.append(prob)
            pass
        final_prob = np.average(np.asarray(probs))
        final_prob = np.round(np.exp(final_prob)*100, 2)
        return final_prob


class DeepSeek33B(LLM):
    def __init__(self, config):
        super().__init__()
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                config.deepseek33b.checkpoint_home)
            self.api_key = config.deepseek33b.key
            self.base_url = config.deepseek33b.api
            openai.api_key = config.deepseek33b.key
            openai.base_url = config.deepseek33b.api
            self.temperature = config.deepseek33b.temperature
            self.top_p = config.deepseek33b.top_p
            self.max_tokens = config.deepseek33b.max_tokens
            self.model = config.deepseek33b.model
            self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        except Exception:
            logger.error(
                "Error loading configuration: llm.key or llm.api, please check the configuration file.")
            exit(-1)

    def get_response(self, messages):
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            # stream=False,
            temperature=self.temperature,
            # top_p=self.top_p,
            max_tokens=self.max_tokens,
        )
        return response.choices[0].message.content

    def get_response_with_prefix(self, messages, prefix='```java\nassertEquals('):
        new_message = pickle.loads(pickle.dumps(messages))
        # fim_url = self.base_url + '/beta'
        fim_url = self.base_url
        # extend_client = OpenAI(api_key=self.api_key, base_url=fim_url)
        prompt = self.tokenizer.apply_chat_template(
            new_message, tokenize=False)
        prompt += '\n### Response:\n'+prefix
        completion = openai.completions.create(
            model=self.model, prompt=prompt, max_tokens=4096)
        return prefix + completion.choices[0].text

    def fim_response(self, prompt, suffix, max_tokens=4096):
        fim_url = self.base_url + '/beta'
        fim_client = OpenAI(api_key=self.api_key, base_url=fim_url)
        response = fim_client.completions.create(
            model="deepseek-chat",
            prompt=prompt,
            suffix=suffix,
            max_tokens=max_tokens
        )
        return response.choices[0].text

    def get_multiple_responses_with_prefix(self, messages, prefix):
        pass


class Phind(LLM):
    def __init__(self, config):
        super().__init__()
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                config.phind.checkpoint_home)
            self.api_key = config.phind.key
            self.base_url = config.phind.api
            self.model = config.phind.model
            openai.api_key = config.phind.key
            openai.base_url = config.phind.api
            self.temperature = config.phind.temperature
            self.top_p = config.phind.top_p
            self.max_tokens = config.phind.max_tokens
            self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        except Exception:
            logger.error(
                "Error loading configuration: judge.key or judge.api, please check the configuration file.")
            exit(-1)

    def get_response(self, messages):
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            # stream=False,
            temperature=self.temperature,
            # top_p=self.top_p,
            max_tokens=self.max_tokens,
        )
        return response.choices[0].message.content

    def get_response_with_prefix(self, messages, prefix='```java\nassertEquals('):
        new_message = pickle.loads(pickle.dumps(messages))
        # fim_url = self.base_url + '/beta'
        fim_url = self.base_url
        # extend_client = OpenAI(api_key=self.api_key, base_url=fim_url)
        prompt = self.tokenizer.apply_chat_template(
            new_message, tokenize=False)
        prompt += prefix
        completion = openai.completions.create(
            model=self.model, prompt=prompt, max_tokens=4096)
        return prefix + completion.choices[0].text

    def fim_response(self, prompt, suffix, max_tokens=4096):
        fim_url = self.base_url + '/beta'
        fim_client = OpenAI(api_key=self.api_key, base_url=fim_url)
        response = fim_client.completions.create(
            model="deepseek-chat",
            prompt=prompt,
            suffix=suffix,
            max_tokens=max_tokens
        )
        return response.choices[0].text

    def get_multiple_responses_with_prefix(self, messages, prefix):
        pass


class Llama3_8B(LLM):
    def __init__(self, config):
        super().__init__()
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                config.llama3.checkpoint_home)
            self.api_key = config.llama3.key
            self.base_url = config.llama3.api
            openai.api_key = config.llama3.key
            openai.base_url = config.llama3.api
            self.temperature = config.llama3.temperature
            self.top_p = config.llama3.top_p
            self.max_tokens = config.llama3.max_tokens
            self.model = config.llama3.model
            self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        except Exception:
            logger.error(
                "Error loading configuration: llm.key or llm.api, please check the configuration file.")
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
                stop='<|eot_id|>',
                logprobs=5,
                best_of=5,
                n=3,
            )
            return response.choices[0].message.content
        except openai.BadRequestError as e:
            logger.error(f'Http request failed, Error: {str(e)}')
            return ''

    def get_response_with_prefix(self, messages, prefix='```java\nassertEquals('):
        try:
            new_message = pickle.loads(pickle.dumps(messages))
            fim_url = self.base_url
            prompt = self.tokenizer.apply_chat_template(
                new_message, tokenize=False)
            prompt += prefix
            completion = openai.completions.create(
                model=self.model, prompt=prompt, max_tokens=4096,
                stop='<|eot_id|>',
                logprobs=5,
                best_of=5,
                n=3,
            )
            return prefix + completion.choices[0].text
        except openai.BadRequestError as e:
            logger.error(f'Http request failed, Error: {str(e)}')
            return ''
        # self.get_response_with_confidence(messages, prefix)

    def fim_response(self, prompt, suffix, max_tokens=4096):
        raise NotImplementedError('fim_response not implemented in Llama3_8B')

    def get_multiple_responses_with_prefix(self, messages, prefix='```java\nassertEquals('):
        try:
            new_message = pickle.loads(pickle.dumps(messages))
            fim_url = self.base_url
            prompt = self.tokenizer.apply_chat_template(
                new_message, tokenize=False)
            prompt += prefix
            completion = openai.completions.create(
                model=self.model, prompt=prompt, max_tokens=4096,
                stop='<|eot_id|>',
                logprobs=1,
                best_of=10,
                n=10,
            )
            choices = [completion.choices[i].text for i in range(10)]
            probs = [self.analyze_prob(
                choice.logprobs.tokens, choice.logprobs.token_logprobs) for choice in completion.choices]
            generated_assertions = [extract_assertion_from_response(
                prefix+choice, normalize=False) for choice in choices]

            return prefix + completion.choices[0].text
        except openai.BadRequestError as e:
            logger.error(f'Http request failed, Error: {str(e)}')
            return ''

    def analyze_prob(self, tokens, token_logprobs):
        probs = []
        for token, prob in zip(tokens, token_logprobs):
            if token == '``':
                break
            probs.append(prob)
            pass
        final_prob = np.average(np.asarray(probs))
        final_prob = np.round(np.exp(final_prob)*100, 2)
        return final_prob

class QwQ32B(LLM):
    def __init__(self, config):
        super().__init__()
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                config.qwq32b.checkpoint_home)
            self.api_key = config.qwq32b.key
            self.base_url = config.qwq32b.api
            openai.api_key = config.qwq32b.key
            openai.base_url = config.qwq32b.api
            self.temperature = config.qwq32b.temperature
            self.top_p = config.qwq32b.top_p
            self.max_tokens = config.qwq32b.max_tokens
            self.model = config.qwq32b.model
            self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        except Exception:
            logger.error(
                "Error loading configuration: llm.key or llm.api, please check the configuration file.")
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
                stop='<|endoftext|>'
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
                    stop='<|endoftext|>'
                )
            except openai.APIError:
                return ''
        return response.choices[0].message.content

    def get_response_with_prefix(self, messages, prefix='```java\nassertEquals('):
        new_message = pickle.loads(pickle.dumps(messages))
        # fim_url = self.base_url + '/beta'
        fim_url = self.base_url
        # extend_client = OpenAI(api_key=self.api_key, base_url=fim_url)
        prompt = self.tokenizer.apply_chat_template(
            new_message, tokenize=False)
        prompt += prefix
        completion = openai.completions.create(
            model=self.model, prompt=prompt, max_tokens=4096, stop='<|endoftext|>')
        return prefix + completion.choices[0].text
        # return self.get_response_with_confidence(messages, prefix)

    def fim_response(self, prompt, suffix, max_tokens=4096):
        fim_url = self.base_url + '/beta'
        fim_client = OpenAI(api_key=self.api_key, base_url=fim_url)
        response = fim_client.completions.create(
            model="deepseek-chat",
            prompt=prompt,
            suffix=suffix,
            max_tokens=max_tokens
        )
        return response.choices[0].text

    def get_multiple_responses_with_prefix(self, messages, prefix='```java\nassertEquals(', best_of=10):
        try:
            new_message = pickle.loads(pickle.dumps(messages))
            fim_url = self.base_url
            prompt = self.tokenizer.apply_chat_template(
                new_message, tokenize=False)
            prompt += prefix
            completion = openai.completions.create(
                model=self.model, prompt=prompt, max_tokens=1024,
                temperature=1.0,
                stop='<|endoftext|>',
                logprobs=1,
                best_of=best_of,
                n=best_of,
            )
            choices = [completion.choices[i].text for i in range(best_of)]
            probs = [self.analyze_prob(
                choice.logprobs.tokens, choice.logprobs.token_logprobs) for choice in completion.choices]
            responses = [prefix + choice for choice in choices]
            return responses, probs
        except openai.BadRequestError as e:
            logger.error(f'Http request failed, Error: {str(e)}')
            return ''

    def analyze_prob(self, tokens, token_logprobs):
        probs = []
        for token, prob in zip(tokens, token_logprobs):
            if token == '```':
                break
            probs.append(prob)
            pass
        final_prob = np.average(np.asarray(probs))
        final_prob = np.round(np.exp(final_prob)*100, 2)
        return final_prob

if __name__ == "__main__":
    import os
    import yaml
    from dotmap import DotMap
    code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))
    with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
        config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))
    model = DeepSeek(config)
    messages = [
        {
            'role':'system',
            'content':"System message."
        },
        {
            'role':'user',
            'content':"User message."
        },
        {
            'role':'assistant',
            'content':"Assistant message."
        }
    ]
    prompt = model.tokenizer.apply_chat_template(messages, tokenize=False)
    response = model.get_response(messages)
    exit(0)