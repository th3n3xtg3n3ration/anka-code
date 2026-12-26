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
| | **2. Language servers** | Errors in other files are seen right after an edit; definitions and uses by type, not by name. | Tried with a real Python and a real TypeScript server; a hanging server delays no turn. |
| | **3. Plugins** | `anka plugin add owner/repo` brings commands, skills and agents. | A public plugin made for another agent installs and works; installing runs nothing. |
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

New ideas go below and wait until a step is done, so that the road does not grow while it is walked.

## Later

- Languages written from right to left.
- Working from the browser: `anka screen` stays a page to look at.
- Network access with approval on Linux.
- Several users and a public address for the API.
