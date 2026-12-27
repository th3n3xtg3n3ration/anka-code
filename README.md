<p align="center">
  <img src="docs/assets/cover.png" alt="Anka Code: Writes code. Runs the tests. Fixes what broke." width="820">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.9%2B-blue.svg" alt="Python 3.9+"></a>
</p>

<p align="center">
  <b>English</b> · <a href="README.tr.md">Türkçe</a>
</p>

Anka Code is a coding agent for your terminal. Tell it what you want in your own
words: it reads the project, makes the change, runs the tests, and fixes what it
broke. You see every step, and saying "take that back" undoes it all.

![Anka finds a bug, asks before editing, fixes it, and runs the test](docs/assets/demo.gif)

<p align="center"><sub>The real console. The answers come from a script, so that the picture stays the same.</sub></p>

## Why Anka

Most agents stop when the tests are green. Weak models write tests that prove nothing, so Anka asks more:

| | |
| --- | --- |
| **Is the test any good?** | New tests must fail on the old code. New lines that no test runs are named, and limits such as `<` are turned around to see whether a test notices (Python, JavaScript, Go). |
| **What else changed?** | The same calls run on the old and the new code (Python). Where the answers differ, the model sees it. |
| **Does it keep the promise?** | Requirements of a spec become checks with random inputs, and a check counts only if it catches a slightly broken copy. |
| **Do two jobs fit together?** | Each works in its own copy. Anka names the ones that touch the same code, tests them together, and only then brings them in. |
| **Which model did it best?** | `anka run --race A,B "task"` lets models compete. Every try must also pass the tests of the others. |
| **What did it decide alone?** | A request always leaves something open. Anka lists what it decided and the other option; say "change the first one" and only that changes. |
| **Does the page really work?** | Anka clicks and types through what you asked for, in a real browser, and keeps the steps as a test that runs again without a model. It also uses the websites you allow, and asks before it sends or buys. |
| **Would another way be better?** | "Go back to my second request and try it with a table." The files go back too, in a copy; compare both ways and keep one. |
| **What if the free limit is used up?** | The next free source goes on in the same conversation, never a paid model. If all rest, Anka waits and goes on by itself. |
| **What if it is wrong?** | "Take that back" undoes the last request. In the window, also one file or one part of it. |

It runs with free and local models, asks before it changes a file, and keeps commands in a sandbox.

## Install

On macOS and Linux, with Git and either Python 3.9 or newer or [uv](https://docs.astral.sh/uv):

```bash
curl -LsSf https://raw.githubusercontent.com/th3n3xtg3n3ration/anka-code/main/install.sh | sh
```

Or with pipx, which also works on Windows:

```bash
pipx install git+https://github.com/th3n3xtg3n3ration/anka-code.git
```

Every version is tested on Macs with Apple and Intel chips, and on Linux and Windows with Intel/AMD
and ARM. On Windows, a sandbox of its own runs the tests of Python projects, without administrator
rights; commands ask first. For the tests of other languages, install Anka inside WSL.

Pick a model. OpenRouter has free ones, and models in a running
[Ollama](https://ollama.com) are found without any setup:

```bash
anka login --provider openrouter
```

Then open a project and start:

```bash
cd my-project
anka
```

Prefer a window? `anka desktop` opens one. It is an app, not a page in your browser, and
installs what it needs after asking.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/desktop-dark.png">
  <img src="docs/assets/desktop-light.png" alt="Anka Desktop: one column with the request, the answer and a question in the box, and the changed files as one small button">
</picture>

<p align="center"><sub>Anka Desktop with example data.</sub></p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/spec-dark.png">
  <img src="docs/assets/spec-light.png" alt="A plan in Anka Desktop: what is unclear, what is missing, a finished task whose text changed, and each requirement with its state">
</picture>

<p align="center"><sub>What you did not say, and which finished work a changed sentence touches. Example data.</sub></p>

## What it does

**You talk, it works**

- Needs no commands: "how much did I spend?", "keep at it until the tests pass", "plan it first".
- Listens while it works. Type at any time; Anka reads it at its next step. `/side` asks beside it.
- Says what it found and what comes next. One line per step; `Ctrl+T` shows the rest.
- Speaks eleven languages; `/language` switches. `/voice` takes spoken requests with a speech program on your computer.
- Takes pictures and PDF files: drop them into the terminal, or press `Ctrl+V`.

**It checks itself**

- Runs your tests on a copy of the project and repairs what it broke: Python, JavaScript, Go, Rust,
  Java, Ruby, Swift, or your own command.
- Runs your linters, and looks at the places that use what it changed.
- Turns a plan into requirements that carry their proof. Change one sentence, and only the work it
  touches is done again.
- Opens the web page it changed and sees what is wrong. With `/point`, or a click in the window, you
  show the element you mean, and get pictures from before and after.

**You stay in charge**

- You see the diff before a file changes. `Shift+Tab` switches to editing freely, or to planning only.
- Commands run without network, without your credentials, and without access outside the project,
  unless you allow one.
- A fake package is caught before it is installed: `requets` for `requests` is always asked about, and
  `/packages` looks for known holes.
- Commands that would wipe the computer, or `main` on a remote, are refused even after a yes, and
  `never_write: [docs/legal]` closes places to every change.
- `anka why app.py:12` names the request behind a line, with its tests and its choices.
- A project someone else made is asked about before its instructions and skills count.
- `private_files: [customers, "*.csv"]` names what no model may read, in tools, search, Git and commands.
- `/new private` starts a conversation that leaves nothing on this computer when it ends.
- After a job, a card says what was tested, what was not, and what it cost.

**It goes on without you**

- `anka work` does queued tasks and applies only changes whose tests pass. `/goal` works until a
  command succeeds, `/loop` repeats a request.
- `/recipe release` follows a plan of steps you can read: some look, some change files, and a command
  proves each. A stopped run goes on where it was, and `/recipe release again` repeats what failed.
- "Run the tests every morning at nine" works also when no console is open; `anka always on` starts it
  with your computer.
- `/parts build the shop: login, search, cart` works on the parts side by side, each in a copy of its own,
  and brings in all of them or none, only when the tests of all together pass.
- `anka watch --comments` starts from your editor: save `# use a cache here AI!` and the change is made.
- `/helper reviewer` works with a helper that keeps its own notes, tasks and goal for your project.
- "Tell me when the checks are through" watches without a model, so waiting costs nothing.
- `anka issue 12` turns a GitHub issue into a tested pull request, `anka ci` repairs failed checks,
  `anka review` reviews a pull request.
- "Look after my pull request" repairs its failed checks and answers new review comments until it is
  merged, never merges itself, and pushes only its own commits.
- "Try the site" starts your project in the background, opens its pages, presses the buttons, and says what is
  broken, with pictures. You see its pointer, and can take the page over at any time.
- "Connect my phone" shows the work on your phone at home; you decide whether it may also write. `/away` tells what you missed.
- `/sessions` lets open conversations hand each other work and ask questions. `/crew` puts several helpers on one aim.
- `anka keep` leaves the console running when you close the terminal; `anka attach` shows it again.
- Takes work from Slack, Discord, Teams and Telegram, only from the people you name.
- Up to four sub-agents take whole tasks at the same time, and others answer questions while the work
  goes on. A fresh copy of the project sets itself up first.

**It fits in**

- Models: Anthropic, OpenAI, Gemini, DeepSeek, OpenRouter, Bedrock, Vertex, Ollama, or any server that speaks the
  OpenAI protocol. Free sources take over from each other; paid ones only if you name them.
- Your own cloud: "connect to Lagari" lets Anka read your Lagari Core projects, prepare plans that you
  approve there, and start, watch and stop jobs.
- MCP servers from a sentence, plugins (`anka plugin add owner/repo`), skills, your own agents, and hooks.
- [VS Code](editors/vscode), scripts (`anka run --json`), and a REST API.
- `anka bench` measures which model is good enough for you, and compares Anka with other agents.

![Anka shows a diff and asks before editing](docs/assets/question.png)

## Everyday use

Plain words are enough for all of this. The commands are there if you like them shorter.

| Type | To |
| --- | --- |
| `fix the failing test` | Ask for anything in your own words |
| `@src/app.py` · `@shot.png` · `@plan.docx` | Mention a file, a picture, a PDF or an Office file |
| `!git status` | Run a command yourself |
| `/plan` | Think a change through before touching files |
| `/review` · `/commit` · `/pr` | Check your changes, commit them, open a pull request |
| `/goal pytest` · `/loop 5m …` | Work until a command succeeds, or repeat a request |
| `take back what you just did` | Or anything else a command below does |
| `/parts GOAL` | Split a goal into parts and work on them side by side |
| `/hooks` · `/backup` · `/log` | Your hooks, everything of yours in one file, and what Anka wrote down |
| `/recipe` · `/helper` | Run a saved plan of steps, or give work to a helper that remembers |
| `/find words` | Search this conversation, with the whole output of commands |
| `/undo` · `/undo 3` · `/redo` | Take back the last request or one before it, and bring it back |
| `/why app.py:12` | See which request wrote a line, and what tested it |
| `/away` | See what finished and what waits for you |
| `/remember` | Note something for all later conversations |
| `/style short` · `/keys` · `/statusline` | Shorter answers, your shortcuts, and the line under the box |
| `/model` · `/theme` | Choose the model, the colors, and the mascot |
| `/help` | See everything else |

## Documentation

- [Usage guide](docs/usage.md): commands, keys, unattended work, settings, API
- [Roadmap](ROADMAP.md): what comes next, and when a step counts as done
- [Architecture](docs/architecture.md) and [known limits](docs/limits.md)
- [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

Anka Code is young: version 0.30 is an alpha. Use it in projects under version
control, and read its changes before you ship them.

## License

[MIT](LICENSE)
