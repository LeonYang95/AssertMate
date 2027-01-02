import os
import tarfile
import re

def get_test_methods(java_code):
    """
    Safely extracts @Test method bodies using a state machine to ignore 
    curly braces inside strings, chars, and comments.
    """
    methods = []
    idx = 0
    while True:
        idx = java_code.find('@Test', idx)
        if idx == -1:
            break
        
        # Find the opening brace of the method
        start_brace = java_code.find('{', idx)
        if start_brace == -1:
            idx += 5
            continue
        
        i = start_brace
        brace_count = 0
        in_string = False
        in_char = False
        in_line_comment = False
        in_block_comment = False
        escape = False
        
        method_body_start = start_brace + 1
        method_body_end = -1
        
        # State machine to safely track curly braces
        while i < len(java_code):
            c = java_code[i]
            
            if in_line_comment:
                if c == '\n':
                    in_line_comment = False
                i += 1
                continue
                
            if in_block_comment:
                if c == '*' and i + 1 < len(java_code) and java_code[i+1] == '/':
                    in_block_comment = False
                    i += 2
                    continue
                i += 1
                continue
                
            if in_string:
                if escape:
                    escape = False
                elif c == '\\':
                    escape = True
                elif c == '"':
                    in_string = False
                i += 1
                continue
                
            if in_char:
                if escape:
                    escape = False
                elif c == '\\':
                    escape = True
                elif c == "'":
                    in_char = False
                i += 1
                continue
                
            if c == '/' and i + 1 < len(java_code):
                if java_code[i+1] == '/':
                    in_line_comment = True
                    i += 2
                    continue
                elif java_code[i+1] == '*':
                    in_block_comment = True
                    i += 2
                    continue
                    
            if c == '"':
                in_string = True
                i += 1
                continue
                
            if c == "'":
                in_char = True
                i += 1
                continue
                
            # Count braces only if we are outside strings, chars, and comments
            if c == '{':
                brace_count += 1
            elif c == '}':
                brace_count -= 1
                if brace_count == 0:
                    method_body_end = i
                    break
                    
            i += 1
            
        if method_body_end != -1:
            methods.append(java_code[method_body_start:method_body_end].strip())
            idx = method_body_end + 1
        else:
            idx += 5 # Failsafe to prevent infinite loops
            
    return methods

def is_only_assertions(method_body):
    """
    Checks if there are NO assignments, try-catch blocks, or standalone method calls.
    Every single statement must start with an assertion.
    """
    # 1. Remove comments
    body = re.sub(r'//.*', '', method_body)
    body = re.sub(r'/\*.*?\*/', '', body, flags=re.DOTALL)
    
    # 2. Remove strings/chars so semicolons inside them don't mess up our split
    body = re.sub(r'"(?:\\.|[^"\\])*"', '""', body)
    body = re.sub(r"'(?:\\.|[^'\\])*'", "''", body)
    
    # 3. Split into statements
    statements = [s.strip() for s in body.split(';') if s.strip()]
    
    if not statements:
        return False
        
    assertion_keywords = ['assert', 'fail', 'verifyException']
    
    for stmt in statements:
        is_assert = False
        for kw in assertion_keywords:
            # Matches: assert*( , org.junit.Assert.assert*( , fail(
            if stmt.startswith(kw) or re.search(r'\b(?:Assert\.)?' + kw + r'[a-zA-Z]*\(', stmt):
                is_assert = True
                break
                
        if not is_assert:
            # If we find a 'try {', 'int a = 1', or 'Object.method()', it immediately returns False
            return False
            
    return True

def analyze_evosuite_tests(base_dir):
    total_tests = 0
    assert_only_tests = 0
    file_count = 0
    
    print(f"Starting to parse directory: {base_dir} ...")
    
    for filename in os.listdir(base_dir):
        if filename.endswith(".tar.bz2"):
            file_count += 1
            filepath = os.path.join(base_dir, filename)
            try:
                with tarfile.open(filepath, "r:bz2") as tar:
                    for member in tar.getmembers():
                        if member.name.endswith(".java") and "_ESTest" in member.name:
                            f = tar.extractfile(member)
                            if f:
                                content = f.read().decode('utf-8', errors='ignore')
                                methods = get_test_methods(content)
                                
                                for m in methods:
                                    total_tests += 1
                                    if is_only_assertions(m):
                                        assert_only_tests += 1
            except Exception as e:
                print(f"Error reading file {filename}: {e}")
                
    print("-" * 30)
    print(f"Analysis complete! Scanned {file_count} archive files.")
    print(f"Total test methods parsed: {total_tests}")
    print(f"Test methods containing ONLY assertions: {assert_only_tests}")
    
    if total_tests > 0:
        ratio = (assert_only_tests / total_tests) * 100
        print(f"Percentage of assert-only tests: {ratio:.2f}%")

def debug_first_few_tests(base_dir):
    print("--- DEBUG PRINT ---")
    count = 0
    for filename in os.listdir(base_dir):
        if filename.endswith(".tar.bz2"):
            filepath = os.path.join(base_dir, filename)
            with tarfile.open(filepath, "r:bz2") as tar:
                for member in tar.getmembers():
                    if member.name.endswith(".java") and "_ESTest" in member.name:
                        f = tar.extractfile(member)
                        content = f.read().decode('utf-8', errors='ignore')
                        methods = get_test_methods(content)
                        for m in methods:
                            print(f"\n[Found in {filename}]:")
                            print(m)
                            count += 1
                            if count >= 2: # Stop after printing 2 tests
                                return

if __name__ == "__main__":
    # TARGET_DIR = "/data/yanglin/integrated_with_EvoSuite/outputs/evosuite-test-suites"
    # if os.path.exists(TARGET_DIR):
    #     analyze_evosuite_tests(TARGET_DIR)
    # else:
    #     print(f"Directory not found: {TARGET_DIR}")
    debug_first_few_tests(os.path.join(os.path.dirname(__file__), "../../../results/rq2_evosuite_baselines/evosuite-test-suites"))