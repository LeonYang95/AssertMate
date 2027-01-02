import os.path
import sys

sys.path.extend(['.', '..'])
import yaml
import pickle

from agents.base.llm import LLM
from dotmap import DotMap


# class Judge():
#     def __init__(self, model: LLM):
#         self.model = model
#         self.system_prompt = "You are an expert in software testing, with 10 years of experience. You are a leader of a software testing team. Should your teammates have any question, you will listen to their stories and give a final judgement."
#         self._history = []
#         pass

#     @property
#     def history(self):
#         return self._history

#     def _verdict_instruction(self, focal_method: str, test_prefix: str, responses: dict) -> str:
#         instruction = f'There are {len(responses)} teammates in your team, and they are writing expected values in assertions.'
#         instruction += f'The method they are going to test is:\n```java\n{focal_method}\n```\n'
#         instruction += f'And they are asked to determine the proper value in the `<expected_value>` part in the test case: \n```java\n{test_prefix}\n```\n'
#         instruction += f'Here are their responses:\n'
#         for member, response in responses.items():
#             instruction += f'Team Member {member}: {response}\n'
#         instruction += 'Please read the codes and the responses, and determine whether they have the same answer regarding the what to fill in the `<expected_value>` part in the assertion. If their answer were different, please answer **NO**. Otherwise, please answer **YES**.'
#         return instruction

#     def _interpretation_instruction(self,processed_assertion:str) -> str:
#         instruction = ('Please do the following:\n'
#                        '- If your previous answer is **NO**, please give them some comment regarding their answers according to your understanding. Please do not repeat their answers.\n'
#                        f'- If your previous answer is **YES**, then fill in the `<expected_value>` part of `{processed_assertion}`. Please just return the complete **assertion statement**.\n')
#         return instruction

#     def _final_verdict_instruction(self, focal_method, test_prefix, responses: dict) -> str:
#         instruction = f'There are {len(responses)} teammates in your team, and they are writing expected values in assertions.'
#         instruction += f'The method they are going to test is:\n```java\n{focal_method}\n```\n'
#         instruction += f'And they are asked to determine the proper value in the `<expected_value>` part in the test case: \n```java\n{test_prefix}\n```\n'
#         instruction += f'Here are their responses:\n'
#         for member, response in responses.items():
#             instruction += f'Team Member {member}: {response}\n'
#         instruction += 'Please read the codes and their responses, and determine what to fill in the `<expected_value>` part in the assertion statement. Please directly response the **assertion statement** wrapped in code block without explanation.'
#         return instruction

#     def _group_final_verdict_messages(self, focal_method: str, test_prefix: str, responses: dict) -> list:
#         instruction = self._final_verdict_instruction(focal_method, test_prefix, responses)
#         messages = []
#         messages.append({
#             'role': 'system',
#             'content': self.system_prompt
#         })
#         messages.append({
#             'role': 'user',
#             'content': instruction
#         })
#         return messages

#     def _group_verdict_messages(self, focal_method: str, test_prefix: str, responses: dict) -> list:
#         instruction = self._verdict_instruction(focal_method, test_prefix, responses)
#         messages = []
#         messages.append({
#             'role': 'system',
#             'content': self.system_prompt
#         })
#         messages.append({
#             'role': 'user',
#             'content': instruction
#         })

#         return messages

#     def _group_interpretation_messages(self, focal_method: str, test_prefix: str, responses: dict,
#                                        first_judge: str,
#                                        processed_assertion:str) -> list:
#         messages = self._group_verdict_messages(focal_method, test_prefix, responses)
#         messages.append({
#             'role': 'assistant',
#             'content': first_judge
#         })
#         messages.append({
#             'role': 'user',
#             'content': self._interpretation_instruction(processed_assertion)
#         })
#         return messages

#     def make_decision(self, focal_method, test_prefix, responses):
#         messages = self._group_verdict_messages(focal_method, test_prefix, responses)
#         response = self.model.get_response(messages=messages)
#         return response

#     def explain_decision(self, focal_method, test_prefix, responses, first_decision, processed_assertion):
#         messages = self._group_interpretation_messages(focal_method, test_prefix, responses, first_decision,processed_assertion)
#         response = self.model.get_response(messages=messages)
#         return response

#     def final_decision(self, focal_method, test_prefix, responses) -> str:
#         messages = self._group_final_verdict_messages(focal_method, test_prefix, responses)
#         self._history = messages
#         response = self.model.get_response(messages)
#         return response

class Summarizer():
    def __init__(self, backend_model:LLM) -> None:
        self.model = backend_model
        self._history = []
        self.system_instruct = "You are a senior programmer and a leader of a software testing team."
        pass
    

    def analyze_differences_and_summarize_checklist(self, **kwargs)->str:
        response = ''
        messages = [
            {'role':'system', 'content':self.system_instruct},
        ]
        expected_value = kwargs['expected_value']
        instruction = '### Problem Definition:\nYour employees have different opinions on writing proper assertions for a Java method, the method under test and the test case are:\n'
        instruction += f"```java\n//Below is the method under test\n{kwargs['focal_method']}\n\n//Here is the test case\n{kwargs['test_prefix']}\n```\n"
        if expected_value in ['assertTrue','assertFalse','assertNull','assertNotNull']:
            instruction += f'They are required to write a proper assertion using {expected_value} or the oppisite assertion method to test the subject mentioned in the comment in the test case.\n'
        else:
            instruction += 'They are required to accomplish the `assertEquals` statement in the test case by filling in the `<expected_value>` part with proper expectations based on the subject that follows.'
        instruction += "Their opinions are:\n\n"
        instruction += f"- **Alice**: {kwargs['member_response']['Alice']}\n\n"
        instruction += f"- **Bob**: {kwargs['member_response']['Bob']}\n\n"
        instruction += f"- **Charlie**: {kwargs['member_response']['Charlie']}\n\n"            
        instruction += "### Requirement:\nNow, please read their answes, and do the following tasks:\n"
        instruction += "1. What are the differences between the three proposed assertions?\n"
        instruction += "2. Summarize the key difference between their opinions.\n"
        instruction += "3. Based on your summarization, list a fact ckeck list.\n\n"
        # instruction += "After constructing, you should generate a checklist based on these differences between candidate assertions. "
        instruction += "You should carefully consider each discrepancy and the reasons behind it, summarizing them into a few checking instructions in the checklist. "
        instruction += "This checklist can guide others to re-examine their answers to eliminate these discrepancies.\n"
        # instruction += "Please note that the subject to be asserted **MUST NOT BE CHANGED**, if anyone does, please give direct and unambigious instruction so that he/she can fix this issue."
        instruction += "Please use `### Checklist` to label the start of the checlist."

        messages.append({
            'role': 'user',
            'content':instruction
        })
        response = self.model.get_response(messages=messages)
        self._history = pickle.loads(pickle.dumps(messages))
        self._history.append({'role':'assistant','content':response})

        if '### Checklist' in response:
            new_response = '### Checklist' +response.split('### Checklist')[1]
        else:
            self._history.append({
                "role":'user',
                'content':'I do not find a `### Checklist` label in your response, please use one to highlight the summarized checklist.'
            })
            response = self.model.get_response(self.history)
            self._history.append({'role':'assistant','content':response})
            new_response = response

        return new_response
    
    @property
    def history(self):
        return self._history

class Judge():
    def __init__(self, backend_model:LLM) -> None:
        self.model = backend_model
        self._history = []
        self.system_instruct = "You are a senior programmer and a leader of a software testing team."
        pass
    
    def analyze_difference(self, **kwargs):
        responses = [x.replace('\n',' ') for x in kwargs['responses']]
        instruction = 'I asked some developers to help me generate an assertion for the test case. They have responsed with different opinions.\n'
        instruction += 'Here are their responses:\n'
        for response in responses:
            instruction += f'- {response}\n'
        instruction += 'Please read their arguments, and find out one crucial difference between them so that others can double-check their answers accordingly.\n'
        messages = [
            {'role':'system', 'content':self.system_instruct},
            {'role':'user', 'content':instruction}
        ]
        return self.model.get_response(messages)



    def verdict(self, **kwargs)->str:
        response = ''
        messages = [
            # {'role':'system', 'content':self.system_instruct},
        ]
        expected_value = kwargs['expected_value']
        instruction = 'Your employees are arguing about writing proper assertions for a Java method, the method under test and the test case are:\n'
        instruction += f"```java\n//Below is the method under test\n{kwargs['focal_method']}\n\n//Here is the test case\n{kwargs['test_prefix']}\n```\n"
        if expected_value in ['assertTrue','assertFalse','assertNull','assertNotNull']:
            instruction += f'They are required to write a proper assertion using {expected_value} or the oppisite assertion method to test the subject mentioned in the comment in the test case.\n'
        else:
            instruction += 'They are required to accomplish the `assertEquals` statement in the test case by filling the `<expected_value>` part.'
        instruction += "Their answers are:\n\n"
        added = 0
        if kwargs['member_response']['Alice'] :
            instruction += f"- **Alice**: {kwargs['member_response']['Alice']}\n\n"
            added +=1
        elif  kwargs['member_response']['Bob'] :
            instruction += f"- **Bob**: {kwargs['member_response']['Bob']}\n\n"
            added +=1
        elif  kwargs['member_response']['Charlie']:
            instruction += f"- **Charlie**: {kwargs['member_response']['Charlie']}\n\n"  
            added+=1
        if added == 0:
            instruction = instruction.replace("Their answers are:\n\n",'Unfortunately, they failed to give any possible assertions. Now I need you to help me write a proper assertion for the given test case.\n')
            instruction += "Let's think step by step:\n"
            instruction += "1. Identify the actual value of the test case, it could either be a value or expression for assertEquals or you need to decide which assert method (e.g., `assertTrue`, `assertFalse`, `assertNull` or `assertNotNull`) is reasonable.\n"
            instruction += "2. Read the method under test and the test case, find out what does the test case do.\n"
            instruction += "3. Based on your analysis, write down the final assertion.."
        else:

            instruction += "Please not that the confidence score only shows how confident they are about their own answer, not the actual correctness.\nLet's think step by step:\n"
            instruction += "1. Identify the actual value in the target assertion.\n"
            instruction += "2. Read the method under test and the test case, find out what does the test case do.\n"
            instruction += "3. Find out what did your teammates suggest as the expected value for the assertion.\n"
            instruction += "4. Judge which one of the proposed assertions is the most reasonable one.\n\n"
        instruction += "Please note that If the expected value has already been declaraed as a variable, it is mandatory to use it in the assertion.\nPlease directly give the assertion statement as the final judgement."
        # instruction += "You must **select one from your teammates'** as the final result, no modification is allowed and you must not use placeholders such as `<expected_value>`. Make sure the final answer of assertion is wraped in a markdown code block."
        
        messages.append({
            'role': 'user',
            'content':instruction
        })
        prefix = ''
        if expected_value in ['assertNull', 'assertNotNull','assertFalse','assertTrue']:
            if 'Null' in expected_value:
                prefix = f'Between `assertNull` and `assertNotNull`, I think the correct assertion is:\n```java\nassert'
                pass
            else:
                prefix = f'Between `assertTrue` and `assertFalse`, I think the correct assertion is:\n```java\nassert'
            pass
        else:
            prefix ='By analyzing the given code, the type of the actual value of `assertEquals` and the opinions of the members, I think the the correct assertion is:\n```java\nassertEquals('
        response = self.model.get_response(messages)
        messages.append({
            'role':'assistant',
            'content': response
        })
        messages.append({
            'role':'user',
            'content':'Thanks for your help. Now I need an assertion statement that can be directly added to the test case, please write down the assertion.\n'
        })
        # response = self.model.get_response(messages)
        response = self.model.get_response_with_prefix(messages=messages,prefix=prefix)
        messages.append({
            'role':'assistant',
            'content':response
        })
        self._history = messages
        return response
    

    def verdict_with_confidence_score(self, **kwargs)->str:
        response = ''
        messages = [
            # {'role':'system', 'content':self.system_instruct},
        ]
        expected_value = kwargs['expected_value']
        instruction = 'Your employees are arguing about writing proper assertions for a Java method, the method under test and the test case are:\n'
        instruction += f"```java\n//Below is the method under test\n{kwargs['focal_method']}\n\n//Here is the test case\n{kwargs['test_prefix']}\n```\n"
        if expected_value in ['assertTrue','assertFalse','assertNull','assertNotNull']:
            instruction += f'They are required to write a proper assertion using {expected_value} or the oppisite assertion method to test the subject mentioned in the comment in the test case.\n'
        else:
            instruction += 'They are required to accomplish the `assertEquals` statement in the test case by filling the `<expected_value>` part.'
        instruction += "Their answers are listed in the following, please noth that the confidence only shows how confident they are about their answer, not the actual correctness:\n\n"
        instruction += f"- **Alice**(Confidence: {kwargs['confidences']['Alice']}): {kwargs['member_response']['Alice']}\n\n"
        instruction += f"- **Bob**(Confidence: {kwargs['confidences']['Bob']}): {kwargs['member_response']['Bob']}\n\n"
        instruction += f"- **Charlie**(Confidence: {kwargs['confidences']['Charlie']}): {kwargs['member_response']['Charlie']}\n\n"            
        instruction += "Please be careful for high confidence but incorrect assertions.\nLet's think step by step:\n"
        instruction += "1. Identify the actual value in the target assertion.\n"
        instruction += "2. Read the method under test and the test case, find out what does the test case do.\n"
        instruction += "3. Find out what did your teammates suggest as the expected value for the assertion.\n"
        instruction += "4. Judge which one of the proposed assertions is the most reasonable one.\n\n"
        instruction += "Please note that If the expected value has already been declaraed as a variable, it is mandatory to use it in the assertion.\n"
        # instruction += "You must **select one from your teammates'** as the final result, no modification is allowed and you must not use placeholders such as `<expected_value>`. Make sure the final answer of assertion is wraped in a markdown code block."
        
        messages.append({
            'role': 'user',
            'content':instruction
        })
        prefix = ''
        if expected_value in ['assertNull', 'assertNotNull','assertFalse','assertTrue']:
            if 'Null' in expected_value:
                prefix = f'Between `assertNull` and `assertNotNull`, I think the correct assertion is:\n```java\nassert'
                pass
            else:
                prefix = f'Between `assertTrue` and `assertFalse`, I think the correct assertion is:\n```java\nassert'
            pass
        else:
            prefix ='By analyzing the given code, the type of the actual value of `assertEquals` and the opinions of the members, I think the the correct assertion is:\n```java\nassertEquals('
        response = self.model.get_response(messages)
        messages.append({
            'role':'assistant',
            'content': response
        })
        messages.append({
            'role':'user',
            'content':'Thanks for your help. Now I need an assertion statement that can be directly added to the test case, please write down the assertion.\n'
        })
        # response = self.model.get_response(messages)
        response = self.model.get_response_with_prefix(messages=messages,prefix=prefix)
        messages.append({
            'role':'assistant',
            'content':response
        })
        self._history = messages
        return response
    



    @property
    def history(self):
        return self._history




if __name__ == '__main__':
    code_base = os.path.abspath(os.path.join(os.path.dirname(__file__), '../'))
    with open(os.path.join(code_base, 'config/basic_config.yaml'), 'r') as reader:
        config = DotMap(yaml.load(reader, Loader=yaml.FullLoader))
    from agents.base.llm import DeepSeek

    model = DeepSeek(config)
    generator = Judge(model)
    focal_method = """
    public static String findLongestCommonSubstring(String s1, String s2) {
        int m = s1.length();
        int n = s2.length();
        int maxLength = 0;
        int endIndex = 0;

        // 创建二维数组用于存储最长公共子串的长度
        int[][] dp = new int[m + 1][n + 1];

        // 填充DP表
        for (int i = 1; i <= m; i++) {
            for (int j = 1; j <= n; j++) {
                if (s1.charAt(i - 1) == s2.charAt(j - 1)) {
                    dp[i][j] = dp[i - 1][j - 1] + 1;
                    if (dp[i][j] > maxLength) {
                        maxLength = dp[i][j];
                        endIndex = i - 1;
                    }
                }
            }
        }

        // 返回最长公共子串
        return s1.substring(endIndex - maxLength + 1, endIndex + 1);
    }
    """
    test_prefix = """
    @Test
    void testFindLongestCommonSubstring() {
        LongestCommonSubstring lcs = new LongestCommonSubstring();

        assertEquals( <expected_value> , lcs.findLongestCommonSubstring("abcdef", "zabckl"));
    }
    """
    responses = ['"abc"', '"```java\nabc\n```"',
                 '"```java\nassertEquals( "abc" , lcs.findLongestCommonSubstring("abcdef", "zabckl"));\n```"']
    response = generator.make_decision(focal_method, test_prefix, responses)
    print(response)
    response = generator.explain_decision(focal_method, test_prefix, responses, response)
    print(response)
    pass
