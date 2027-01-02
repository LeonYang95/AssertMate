import pickle
from abc import ABC, abstractmethod

from loguru import logger


class Generator(ABC):
    def __init__(self, model, debate_sys_prompt):
        self._history = []
        self.model = model
        self.character_to_id = {
            'CoTGenerator': 1,
            'AutoCoTGenerator': 2,
            'NaiveGenerator': 3,
            'RAGGenerator': 4,
            'FourStepCoTGenerator': 5
        }
        self.generator2user = {
            'RAGGenerator': 'Alice',
            'NaiveGenerator': 'Bob',
            'FourStepCoTGenerator': 'Charlie'
        }
        self._candidate_dict = {
            'number': '0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 200, 404, 500',
            'boolean': 'true, false'
        }
        self.debate_system_prompt = debate_sys_prompt

    def _record_history(self, role, content):
        self._history.append({'role': role, 'content': content})

    @property
    def history(self):
        return self._history

    def update_history(self, history):
        self._history = pickle.loads(pickle.dumps(history))

    @abstractmethod
    def generate_assertEquals(self, **kwargs):
        pass

    @abstractmethod
    def generate_assertNullValue(self, **kwargs):
        pass

    @abstractmethod
    def generate_assertBoolean(self, **kwargs):
        pass
    
    def clear_history(self):
        self._history.clear()

    @abstractmethod
    def refine(self, **kwagrs):
        pass

    def refine_no_judge(self, **kwargs) -> str:
        try:
            assert 'prev_responses' in kwargs
        except AssertionError:
            logger.error('Missing required arguments: prev_responses')
            exit(-1)
        if 'test_case_local_variables' in kwargs:
            vars = kwargs['test_case_local_variables']
        else:
            vars = []
        first_round_responses = kwargs['prev_responses']
        first_round_response = ''
        for character, response in first_round_responses.items():
            if character == self.__class__.__name__:
                continue
            first_round_response += f'- **Colleague{self.character_to_id[character]}**: {response}\n'
            pass
        # First round: Understand the intention of the focal method
        messages = self.history
        var_hints = '\n'.join(vars)
        refine_instruction = f"Now you and your collaborators seem to have different opinion on what to fill in the `<expected_value>`.\n" + \
                             f"Their answers are:\n{first_round_response}\n" + \
                             f"Please rethink your answer and provide a refined one.\n"
        if var_hints != '':
            refine_instruction += f"Here are some local variables defined in the test case, you may need them:\n```java\n{var_hints}\n```\n"
            refine_instruction += 'Please write down your refined answer.'

        messages.append({
            'role': 'user',
            'content': refine_instruction
        })
        response = self.model.get_response_with_prefix(messages=messages, prefix='```java\nassertEquals(')
        self._history = pickle.loads(pickle.dumps(messages))
        self._record_history('assistant', response)
        return response

    def clarify_answer(self) -> str:
        new_messages = self.history + [{
            'role': 'user',
            'content': 'OK, I understand your thoughts, now I need a short answer of what does the assertion finally look like. Please write down your answer.'
        }]
        self._history = pickle.loads(pickle.dumps(new_messages))
        return self.model.get_response_with_prefix(new_messages)

    def type_to_predefined_candidates(self, expected_value_type):
        return self._candidate_dict.get(expected_value_type, None)

    def _group_debate_messages(self, focal_method: str, test_prefix: str, statements: dict, expected_value:str) -> list:
        instruction = 'You and other teammates are asked to accomplish the following test case:\n```java\n' + test_prefix + '\n```\n'
        instruction += 'And the method under test is:\n```java\n' + focal_method + '\n```\n\n'
        instruction += 'Here are your answers:\n'
        for character, statement in statements.items():
            instruction += f'- {character}: {statement}\n'
        cur_user = ''
        other_users = []
        for generator, user in self.generator2user.items():
            if self.__class__.__name__ == generator:
                cur_user = user
            else:
                other_users.append(user)
        other_user_str = ' and '.join(other_users)
        instruction += (
            f'\n\nNow you are in a debate with other users. Remember you are **{cur_user}**. What do you think about the opinions of {other_user_str}?'
            ' Please give your final answer of the assertion statement starting with “I think the answer should be” and explain very shortly starting with “Explanation: ”.')
        messages = []
        messages.append({
            'role': 'system',
            'content': self.debate_system_prompt
        })
        messages.append({
            'role': 'user',
            'content': instruction
        })
        return messages

    def debate(self, **kwargs):
        focal_method = kwargs['focal_method']
        test_prefix = kwargs['test_prefix']
        statements = kwargs['statements']
        messages = self._group_debate_messages(
            focal_method=focal_method, test_prefix=test_prefix,
            statements=statements, expected_value = kwargs['expected_value'])
        # response = self.model.get_response_with_prefix(
        #     messages=messages,
        #     prefix='I think the answer should be:\n```java\nassertEquals(')
        response = self.model.get_response(messages)
        self._history = messages
        self._record_history(role='assistant', content=response)
        return response

    def debate_with_others(self, **kwargs):
        other_opinions = kwargs['other_opinions']
        response_prefix = kwargs['response_prefix']
        self_answer = kwargs['answer']
        messages = self.history
        
        if len(other_opinions) == 2:
            instruction = "Your colleagues have different opinions:\n"
            pass
        else:
            instruction = "Your colleague has a different opinion:\n"
            pass
        
        member_names = ""
        for role, statement in other_opinions.items():
            instruction += f"- {role}: {statement}\n"

        instruction +='\n'
        instruction += f'Remember, your answer is `{self_answer}`.'
        instruction += "Now I need one assertion that contains the correct expected value for the assertion. And you are going to debate with your colleagues.\n"
        instruction += "Let's think step by step:\n"
        instruction += f"- Please simulate the test case's execution, and gathering the results.\n"
        instruction += f"- Understand the differences between your answer and the opinion(s) from your colleague?\n"
        instruction += f"- Based on your analysis, what value do you think is more likely to help the test case pass without errors?\n"
        messages.append({
            'role':'user',
            'content':instruction
        })
        response = self.model.get_response(messages)
        messages.append({
            'role':'assistant',
            'content':response
        })
        messages.append({
            'role':'user',
            'content': "OK, thanks for your comment. Now I need an complete assertion statement and an argument of why your answer is corect."
        })
        # response = self.model.get_response(messages)
        response = self.model.get_response_with_prefix(messages, prefix = response_prefix)
        self.update_history(messages)
        self._record_history('assistant', response)
        return response

    def debate_with_others_with_confidence(self, **kwargs):
        other_opinions = kwargs['other_opinions']
        other_probs = kwargs['other_probs']
        response_prefix = kwargs['response_prefix']
        self_answer = kwargs['answer']
        messages = self.history
        
        if len(other_opinions) == 2:
            instruction = "Your colleagues have different opinions:\n"
            pass
        else:
            instruction = "Your colleague has a different opinion:\n"
            pass
        
        member_names = ""
        for role, statement in other_opinions.items():
            instruction += f"- {role} (Confidence:{other_probs[role]}%): {statement}\n"

        instruction +='\n'
        instruction += f'Remember, your answer is `{self_answer}`.'
        instruction += "Now I need one assertion that contains the correct expected value for the assertion. And you are going to debate with your colleagues.\n"
        instruction += "Please note that the confidence level only means how confident they are about their answer, not the confidence level of the correctness. \nLet's think step by step:\n"
        instruction += f"- Check the actual value from the test case. Assertion that is targeting at a different actual value should not be considered.\n"
        instruction += f"- Findout the execution results of the actual value according to the test logic of the given test case.\n"
        instruction += f"- Based on your analysis and the answers from other colleagues, which assertion do you think is more likely to help the test case pass without errors?\n"
        messages.append({
            'role':'user',
            'content':instruction
        })
        response = self.model.get_response(messages)
        messages.append({
            'role':'assistant',
            'content':response
        })
        messages.append({
            'role':'user',
            'content': "OK, thanks for your comment. Now I need an complete assertion statement and an argument of why your answer is corect."
        })
        # response = self.model.get_response(messages)
        responses, probs = self.model.get_multiple_responses_with_prefix(messages, prefix = response_prefix, best_of=5)

        # Select the one with the highest probs
        max_prob_idx = [index for index, prob in sorted(enumerate(probs), key = lambda x:x[1], reverse=True)][0]
        response = responses[max_prob_idx]
        prob = probs[max_prob_idx]
        self.update_history(messages[:-3])
        self._record_history('assistant', response)
        return response , prob




    def _construct_instruction_for_differential_based_refine(self, guide, expected_value) -> list:
        instruction = "Now you and your teammates have different opinions and your supervisor have given his advise on how to justify your answer."
        instruction += f'His advices are as follows:\n{guide}\n'
        instruction += f'Please read his advice and decide whether you need to change your answer. You can choose either hold onto your answer or change your answer if necessary. But there are some rules that you need to follow:\n'
        if expected_value in ['assertTrue','assertFalse']:
            instruction += f"- Either way, you **MUST** use `assertTrue` or `assertFalse` to check the result. You must give a **DIRECT PREDICTION** that is likely to pass execution based on your analysis and the advise.\n\n"
            pass
        elif expected_value in ['assertNull','assertNotNull']:
            instruction += f"- Either way, you **MUST** use `assertNull` or `assertNotNull` to check the result. You must give a **DIRECT PREDICTION** that is likely to pass execution based on your analysis and the advise.\n\n"
            pass
        else:
            instruction += f"- Either way, you **MUST** use `assertEquals` to verify the result, and **MUST NOT** use `<expected_value>` in the final response.\n\n"
        instruction += f'- The final assertion **MUST BE** surrounded by a code block in the format of markdown.'
        return instruction

    def differential_based_refine(self, **kwargs):
        guide = kwargs['guide']
        messages = kwargs['history'][self.__class__.__name__]
        expected_value = kwargs['expected_value']
        # actual_value = kwargs['actual_value']
        messages.append({
            'role':"user",
            'content':self._construct_instruction_for_differential_based_refine(guide, expected_value)
        })
        if expected_value in ['assertTrue','asertFalse','assertNull','assertNotNull']:
            prefix = 'Based on the advise, the final assertion should be:\n\n```java\nassert'
        else:
            prefix = 'Based on the advise, the final assertion should be:\n\n```java\nassertEquals('
        # response = self.model.get_response_with_prefix(messages, prefix=prefix)
        response = self.model.get_response(messages)
        self._history = messages
        self._record_history(role='assistant', content=response)
        return response

    def cross_validation_revise(self, **kwargs):
        base_messages = self.history[:-1]
        other_responses = kwargs['other_responses']
        prefix = kwargs['prefix']
        revised_responses = []
        for _, response in other_responses.items():
            argument = response['argument']
            new_response = self.model.get_response_with_prefix(base_messages, prefix=argument + '\n\nBased on the above analysis, '+prefix)
            revised_responses.append(new_response)
        return revised_responses

    def guided_refine(self, **kwargs):
        difference = kwargs['difference']
        previous_answers = kwargs['previous_answers']
        prefix = kwargs['prefix']
        messages = pickle.loads(pickle.dumps(self.history))
        instruction = "Now I have some different answers for the assertion to be added in the test case:\n"
        for ans in previous_answers:
            instruction += f'- {ans}\n\n'
        instruction += "Also, your superviser also made a comment about the differences between the answers:\n"
        instruction += f"\t{difference}\n\n"
        instruction += "Please provide a refined answer based on these information"
        messages.append({
            'role':'user',
            'content':instruction
        })
        self._history = messages
        revised_response =self.model.get_response_with_prefix(messages, prefix)
        self._record_history('assistant', revised_response)
        return revised_response
