# Roadmap

The road to Anka Code 1.0, one step at a time. The goal: with the same model, Anka solves more real
tasks than any other coding agent, and is a pleasure to work with. A step is done when its last column
is true and a test or a measurement shows it. Work goes from the top down; the first open step is next.

## Built

| | Step | What it gives you |
| --- | --- | --- |
| ✅ | **Agent and console** | Plan, edit, run, test, repair, undo, in a sandbox. |
| ✅ | **Checks beyond passing tests** | New tests must fail on the old code, untested lines are named, limits are tried the other way. |
| ✅ | **Work without you** | A queue, goals, timers, parallel attempts, sub-agents. |
| ✅ | **GitHub** | Issues, failed CI, pull request comments and reviews. |
| ✅ | **Plain words** | Say what you want in any language; no command to learn, with small models too. |
| ✅ | **Screen** | `anka screen` shows the work in the browser. |
| ✅ | **Side by side** | `anka --worktree`, and MCP prompts and resources. |

## The road to 1.0

| | Step | What it gives you | Done when |
| --- | --- | --- | --- |
| | **1. Anka Desktop** | An app with its own window for macOS, Windows and Linux: projects and conversations, the plan, the changes as diffs, allow and deny, specs and the queue. | A task goes from the request to an approved change without a terminal, on macOS and on Windows. |
| ✅ | **2. Language servers** | Errors in other files are seen right after an edit; definitions and uses by type, not by name. | Tried with a real Python and a real TypeScript server; a hanging server delays no turn. |
| ✅ | **3. Plugins** | `anka plugin add owner/repo` brings commands, skills and agents. | A public plugin made for another agent installs and works; installing runs nothing. |
| | **4. Measured against others** | The same model and tasks in Anka and in other agents, with the numbers in `docs/comparison.md`. | At least two other agents, three rounds each, repeatable with one command. |
| | **5. Ahead with small models** | What the measurement shows Anka loses is repaired, one cause at a time. Ideas and their numbers: [research](docs/research.md). | Anka solves more tasks than each measured agent with the same free model, over three rounds. |
| | **6. A harder measure** | Thirty tasks from real repositories in five languages, in place of small ones. | Runs with `anka bench --level real`, and the numbers of step 5 are taken again. |
| | **7. Sees what it builds** | Anka opens the web page it changed, looks at it and at its errors, and corrects it. | A broken layout and a script error are both found and fixed without a hint. |
| | **8. Long work** | A task of many hours goes on after a restart, a used-up limit or a full conversation. | A task is killed at ten random moments and still ends with the right result. |
| | **9. In the editor** | The VS Code panel does what the console does; other editors through ACP. | Approvals, diffs and plans work in VS Code and in one ACP editor. |
| | **10. Easy to get** | One line to install on macOS, Linux and Windows: PyPI, Homebrew, the VS Code Marketplace. | A new computer goes from nothing to a first answer in two minutes. |
| | **11. Outside eyes** | A security review by someone else, and native speakers read the translations. | The findings are repaired or listed in `docs/limits.md`. |
| 🏁 | **1.0** | Settings and commands stay as they are from here on. | Steps 1 to 11 are done. |

Steps 10 and 11 need the owner of the project: accounts, and people.

New ideas wait under "Later" until a step is done, so that the road does not grow while it is walked.

## How Anka gets ahead

Copying what others have makes Anka equal, not better. These parts belong to steps 5 and 8. Each one
answers a cause for which tasks are lost, found in our own runs, in the open source of other agents, or
in [published measurements](docs/research.md). A part stays only if paired runs show that it helps.

| | Part | Why it should win |
| --- | --- | --- |
| | **Never dies in silence** | An empty, cut-off or stuck reply is answered with the next concrete step instead of ending the task. |
| | **Understands clumsy models** | Calls written as text, wrong names and nearly right edits are read as they were meant, if there is only one meaning. |
| | **Room for small models** | Context, tools and old results are measured by the window the model really has. |
| | **Proof picks the winner** | Several tries, and the one whose new test fails on the old code and passes on the new is taken. |
| | **Knows each model** | Anka counts, on this computer only, which edits, calls and formats go wrong with a model, and offers it those that work. |
| | **Points at the code** | The request starts with the places whose names fit it, and an edit with the tests that belong to it. |
| | **A small team of free models** | One writes, another reads the change without knowing the request, a third steps in when both fail. |
| | **Learns from the project** | What finally worked, such as how to run the tests, is remembered with its proof and dropped when it fails. |
| | **Shows its proof** | Every finished task says what was tested, what was not, and how to see it for yourself. |
| | **Open numbers** | Anyone can repeat the comparison with one command, and the tasks we lose are listed too. |

## The best of the others, one step further

What people like most in other agents, and what Anka adds to it. Each part is done when its last column
is true and a test shows it.

| | Seen in | What it is there | What Anka adds |
| --- | --- | --- | --- |
| ✅ | Cursor | Click an element of your page and say what to change. | Pictures before and after, and a list of what else moved though nobody asked. |
| ✅ | Cursor, Kilo Code | Several models work on one task, you compare. | Every try must also pass the tests of the others; proof picks the winner, and the rest stop to save money. |
| ✅ | Kiro | The requirements of a spec become tests with random inputs. | A test counts only if it fails on a slightly broken copy; the smallest failing input is shown. |
| ✅ | Codex, Kilo Code | Comments on lines of a diff in the app. | One file or one hunk can be taken back, and a proof card says what was tested and what was not. |
| ✅ | Codex, Cursor | Several conversations at once, each in its own copy. | Before they meet, Anka says which changes touch the same code, and tests them together. |
| ✅ | Measured here | Good tests of its own, and still wrong. | The same calls run on the old and the new code; where the answers differ, the model sees it. |

### Next in this list

The best of each product, taken from its own pages and code in December 2026, and what Anka adds.

| | Seen in | What it is there | What Anka adds |
| --- | --- | --- | --- |
| ✅ | Kiro | Specs in a window, comments on passages, tasks in waves, bug-fix specs. | A changed sentence shows which finished work it touches, and only that is done again; each requirement carries its proof. |
| ✅ | Kiro | Go on from any turn in a new conversation. | The new one also gets the files as they were at that turn, in its own copy. |
| ✅ | Cursor, Claude desktop | The agent clicks, types and reads the console in a built-in browser. | It plays through what the request describes and keeps that as a test that can be run again. |
| | Antigravity | Plans, pictures and recordings to look at instead of logs. | One page after hours away: what is finished and proved, what was decided without you, what waits for you. |
| | Claude desktop, Cursor | See and steer the work from the phone. | Off until you switch it on, paired by a code, look and stop first, no foreign server in between. |
| | Codex, Claude desktop, Devin | A notice when a job ends. | A sound if you like, and the result of the tests in the notice. |
| ✅ | OpenCode | An edit that misses is answered with the nearest lines. | A change that is already there is recognized, and several edits go in one call, all or none. |
| ✅ | OpenCode, Hermes | A long conversation is shortened step by step to fit a small window. | It can be taken back, and your own words are never lost. |
| ✅ | Pi, Crush | Long output is kept in a file. | The model is told the exact call that reads the rest. |
| | Hermes, Qwen Code | A model that repeats itself is steered instead of stopped. | Also in sub-agents and in the queue, with a limit you set for how many run at once. |
| | oh-my-pi | Edits name lines by a short mark. | Offered only to the models for which our own measurement shows a gain. |
| ✅ | Cursor, Git AI | Which request wrote a line. | Also what proved it; free, and nothing leaves the computer or enters the repository. |
| | Claude Code, Kiro | The console says what it found and does next; steps open on demand. | Works with small models too, and a claim never counts as a result. |
| | Kiro, Claude Code, Grok | A long command goes on in the background. | The work never ends as done while a check still runs. |
| | Kilo Code, Grok | Go on with a conversation of another agent. | Only on your word, as data, with secrets hidden. |
| | Kiro, Grok | Work for several agents as a recipe that can be run again. | You say it once in plain words; the recipe is a file you can read, and waiting costs no model calls. |
| | Grok, Kiro | All running conversations on one screen. | What waits for you comes first, and is answered there. |
| | Nobody found yet | An earlier request is taken back and the later ones stay. | All or nothing, tried with the tests, and undone in one step. |
| ✅ | Every product's users | Work goes on when a free limit is used up. | The next free source takes over in the middle of the task; never a paid one. |
| ✅ | Nobody found yet | The agent decides in silence what the request left open. | It says what it decided, with the other option, and changes one on your word. |
| | Nobody found yet | A sentence of the request is forgotten, and the tests do not notice. | Someone who has not seen the solution turns each sentence into an example, and it is run. |

## Later

- Languages written from right to left.
- Working from the browser: `anka screen` stays a page to look at.
- Network access with approval on Linux.
- Several users and a public address for the API.
