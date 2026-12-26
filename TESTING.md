# Testing

A change that is not tested is not done, and testing is not the work: the short check runs while you
build, the whole suite once before a release.

| Command | What it runs | When |
| --- | --- | --- |
| `python tools/check.py` | Formatting, lint, the docs, and the tests of the files that changed | while you work, and before each commit |
| `pytest` | Everything | once before a release; GitHub runs it on Linux with two versions of Python, and on Windows |
| `anka bench --level all` | Thirty tasks (six basic, 24 harder) with a real model, judged by tests it never sees | before and after a change to prompts, tools or checks |

## What a change brings

| A change to | Brings |
| --- | --- |
| Any code | A test that fails without it |
| A bug | The test that would have found it |
| A command or a slash command | Its line in `docs/usage.md`; `tests/test_docs.py` fails without it |
| A text for people | Its translation in every language; `test_language.py` fails without it |
| A prompt, a tool or a check of the model's work | Numbers from before and after, at least three rounds each |
| Something a stranger's text can reach | A test in which that text tries to give an order |
| A limit found | Its row in `docs/limits.md` |
| A roadmap step | Its tick, once its "Done when" was seen to be true |

## When a test fails only sometimes

Run it alone. If it passes, find out which limit of time or space it met, and say so; never call it
"flaky" without a cause. Compare with the last release before blaming the change, or before clearing it.
