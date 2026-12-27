# Anka as a Python library

`anka.library` runs the same engine as `anka run`. Each step is an event, the same lines that
`anka run --events` writes. A question of the agent waits for your `answer`, and a run ends
with `stop`. `Run` is for scripts and works in a thread; `AsyncRun` is for asyncio programs.

## Example 1: run a task and read its events

```python
from anka.library import Run

with Run("add a test for the parser", root=".") as run:
    for event in run.events():
        if event["type"] == "message":
            print(event["text"])
result = run.wait(timeout=600)
print(result["status"])
```

## Example 2: answer a question of the agent

```python
from anka.library import Run

run = Run("ask", root=".", approval="Safe").start()
for event in run.events():
    if event["type"] == "question":
        run.answer("yes")
result = run.wait(timeout=600)
assert result["status"] == "planned"
```

## Example 3: stop a run from asyncio

```python
import asyncio
from anka.library import AsyncRun


async def main():
    run = AsyncRun("forever", root=".")
    await run.start()
    async for event in run.events():
        if event["type"] == "start":
            await run.stop()
    return await run.wait(timeout=60)


result = asyncio.run(main())
assert result["status"] == "stopped"
```

## Events

Each event is a dict with a `type`: `start` (task_id, workspace), `message` (text), `question`
(text: the agent waits for `answer`), and `end` (status and the outcome, as `anka run --json`
gives it). Other types are the same as in `anka run --events`, such as `text`, `tool` and `tests`.

## Limits

`Run.answer` answers the oldest open question; it is not checked against the question's text.
`wait` with a timeout does not stop the run. Budget, approval mode and model are the same as the
command's: a run in `Safe` asks for each change that needs a yes, and a question nobody answers
keeps the run waiting until `stop`. Only the examples and the fake engine of the tests were run;
a real model was not called.

## JavaScript and TypeScript

`packages/js` (the package `anka-code`, not yet published) runs the same engine from Node 18 or
later. It starts `anka run --events --answers` and gives the same events as promises. `run(task,
options)` starts the run at once; `options` are `budget`, `approval`, `root`, `model`, `command`
(default `anka`), `commandArgs` and `env`. The types are in `index.d.ts`.

```js
import { run } from "anka-code";

const running = run("say hi", { root: ".", budget: 1 });
for await (const event of running.events()) {
  if (event.type === "message") console.log(event.text);
}
const result = await running.wait(600);
console.log(result.status);
```

A question of the agent comes as a `question` event; `answer(text)` gives the reply and resolves
to `true`, or `false` when no question waits. `answer` takes the oldest question, so answer each
question as it comes.

```js
import { run } from "anka-code";

const running = run("write hello.txt", { root: ".", approval: "Safe", budget: 1 });
for await (const event of running.events()) {
  if (event.type === "question") await running.answer("y");
}
const result = await running.wait(600);
console.log(result.status);
```

`stop()` asks the run to end (SIGINT on macOS and Linux, a kill on Windows); the result then says
`stopped`. `wait(seconds)` resolves to the result, which is the last event without its `type`;
past the time it rejects with a `TimeoutError`, and the run goes on.

```js
import { run } from "anka-code";

const running = run("a long task", { root: "." });
for await (const event of running.events()) {
  if (event.type === "start") await running.stop();
}
console.log((await running.wait(60)).status);
```

A program that ends without a result gives the status `failed`; its standard error is in
`running.stderr`, which may hold text of the run, so it is not part of the error message. The
examples above are run by `packages/js/test/docs.test.mjs`, with a scripted model and no network.
