import sys
import os

# Add test_execution to sys.path so that `from utils.JavaAnalyzer import ...` works
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../RQ1/scripts/test_execution')))

# Now import and run the real UTExecutor
exec(open(os.path.join(os.path.dirname(__file__), '../../RQ1/scripts/test_execution/utils/UTExecutor.py')).read())
