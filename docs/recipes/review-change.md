description: Review the current change with two readers, then let a judge keep only the real problems
inputs: [change]

## 1. Read the change
agent: reviewer

Read the change {change} in this project: the files it touches and what each changed part is for. List the files and the lines.

## 2. Look for correctness problems
agent: reviewer

Using this reading of the change, look for bugs, missing cases and broken promises. Quote the file and line of each. Do not suggest style changes.
{result of 1}

## 3. Keep the real problems
agent: judge
needs: 1, 2

Here is the reading and the findings. Keep only those that the code really shows, and say why in one line each. Drop the rest.

Reading: {result of 1}

Findings: {result of 2}
