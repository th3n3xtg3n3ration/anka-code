description: Write tests for one module, then make them pass
inputs: [module]

## 1. Find the module and its tests
agent: reader

Find the module {module} and the tests that already cover it. Name the public functions and the tests that exist for them, with files and lines.

## 2. Write the missing tests
needs: 1
check: python -m pytest -q tests
tries: 3

Add tests for the public functions of {module} that no test covers yet, in the tests folder beside the others. Each test must check one behaviour and fail if that behaviour is broken. Make no change to the module itself.
{result of 1}
