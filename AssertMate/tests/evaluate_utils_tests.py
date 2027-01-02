import sys
sys.path.extend(['.','..'])
from utils.postprocessing import extract_assertion_from_response

input = """
I think the answer should be:
```java
assertEquals(
        2,
        findMethods(SubClassToExamine.class, "setFooBar",
                ParamCount.constant(1)).size());
```
This test case is checking if the `findMethods` method is correctly identifying methods in `SubClassToExamine` that have the name "setFooBar" and exactly one parameter. 

The `assertEquals` method is expecting the size of the list returned by `findMethods` to be 2. It means there are 2 methods in `SubClassToExamine` that match the given criteria, and those methods are returned by `findMethods`. 

If the test case fails, it will indicate that the `findMethods` method is not giving the correct number of methods that match the criteria. 

Please note that the value '2' is a placeholder since it depends on how many methods in `SubClassToExamine` have the name "setFooBar" and exactly one parameter. The actual value should be replaced with the correct number.

"""

print(extract_assertion_from_response(input))