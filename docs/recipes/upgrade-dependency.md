description: Upgrade one dependency in small steps, and keep the tests green after each one
inputs: [package, version]

## 1. Find the pin and its uses
agent: reader

Find where {package} is declared and imported in this project. List the files and lines, and any code that depends on its old behaviour.

## 2. Move the pin
needs: 1
check: python -m pytest -q
tries: 3

Change the version of {package} to {version} where it is declared, and change the code that breaks because of it. Keep the change as small as the new version allows.
{result of 1}

## 3. Say what changed
agent: reader
needs: 2

Write the lines a reader of the changelog needs: the new version, what changed for the user, and what was done about it. Do not change any file; answer with the text.
