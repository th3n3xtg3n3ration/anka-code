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

<p align="center"><sub>A real session with a free model, in real time.</sub></p>

## Install

On macOS and Linux, with Git and either Python 3.9 or newer or [uv](https://docs.astral.sh/uv):

```bash
curl -LsSf https://raw.githubusercontent.com/th3n3xtg3n3ration/anka-code/main/install.sh | sh
```

Or with pipx, which also works on Windows:

```bash
pipx install git+https://github.com/th3n3xtg3n3ration/anka-code.git
```

On Windows, Anka cannot test its changes yet, because there is no sandbox. Install it
inside WSL to get everything.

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

## What it does

- **Needs no commands.** "How much did I spend?", "keep at it until the tests pass", "plan it
  first": say it in your own language, and Anka runs the command that does it.
- **Tests its work.** After a change, Anka runs your tests (Python, JavaScript, Go,
  Rust, Java, Ruby, Swift, or your own command) on a copy of the project and repairs
  failures it caused. It also checks that its new tests fail
  without the change, names new lines that no test runs, and tries limits such
  as `<` the other way to see whether a test notices (Python, JavaScript, Go).
- **Asks first.** You see the diff before a file changes. `Shift+Tab` switches to
  editing freely, or to planning only.
- **Stays in a sandbox.** Commands run without network, without your credentials,
  and without access outside the project, unless you allow one.
- **Tries things out.** Anka starts your development server, reads its output, and
  stops it again.
- **Goes back.** `/undo` reverts everything the last request changed.
- **Listens while it works.** Type at any time; Anka reads it at its next step.
- **Works while you are away.** Queue tasks and run `anka work`: only changes
  whose tests pass are applied. Tasks can run side by side, and a stronger model
  can take over when a cheap one fails.
- **Shares the work.** Up to four sub-agents take whole tasks at the same time, on copies
  of the project; you approve what comes back.
- **Has a window of its own.** `anka desktop` shows projects, conversations, changes and specs
  in an app, where you ask, allow and take back.
- **Works side by side.** Each job in its own copy; Anka says which ones touch the same code and
  tests them together before they come in. `anka run --race` lets models compete, and tests decide.
- **Sees what a change changed.** The same calls run on the old and the new code, and the model
  hears where the answers differ.
- **Looks at its web pages.** Anka opens the page it changed, sees what is wrong, and corrects it.
- **Takes plugins.** `anka plugin add owner/repo` brings commands, skills and agents.
- **Shows it on a screen.** `anka screen --open` is a local page with the running plan, the
  task queue, specs, and changes.
- **Solves GitHub issues.** `anka issue 12`, or a label, leads to a tested pull request.
  `anka ci` fixes what failed GitHub checks complain about, and `anka review` reviews a
  pull request.
- **Tests while you write.** `anka watch` runs the affected tests after each save and offers to
  fix what fails.
- **Knows its way around.** A code map shows where things are defined and used, and
  after an edit, Anka looks at the places that use what it changed.
- **Uses the model you choose.** Anthropic, OpenAI, Gemini, DeepSeek, OpenRouter,
  a local model through Ollama, or any server that speaks the OpenAI protocol. Others
  can take over when its limit is used up.
- **Looks at pictures and PDF files.** Drop them into the terminal, or press `Ctrl+V`.
- **Searches the web.** Stack Overflow without any setup, everything with a key.
- **Learns new tools.** Connect MCP servers for tools, prompts and resources; Anka asks before it
  uses a tool.
- **Works side by side.** `anka --worktree` gives a second console its own folder and branch.
- **Follows your rules.** Linters after each change, hooks around each step, and
  skills and agents that you describe in a text file.
- **Can be measured.** `anka bench` shows which model is good enough for you, and compares
  Anka with other agents.
- **Works in VS Code.** [An extension](editors/vscode) has a panel to ask and go on, and
  shows each tested change as a diff.
- **Fits into scripts.** `anka run --json` answers with a patch and a test result.
- **Speaks your language.** The console comes in eleven languages; `/language` switches.

![Anka shows a diff and asks before editing](docs/assets/question.png)

## Everyday use

Plain words are enough for all of this. The commands are there if you like them shorter.

| Type | To |
| --- | --- |
| `fix the failing test` | Ask for anything in your own words |
| `@src/app.py` · `@shot.png` | Mention a file or a picture |
| `!git status` | Run a command yourself |
| `/plan` | Think a change through before touching files |
| `/review` · `/commit` · `/pr` | Check your changes, commit them, open a pull request |
| `/goal pytest` · `/loop 5m …` | Work until a command succeeds, or repeat a request |
| `take back what you just did` | Or anything else a command below does |
| `/undo` · `/rewind` | Take back the last request, or go back further |
| `/remember` | Note something for all later conversations |
| `/model` · `/theme` | Choose the model, the colors, and the mascot |
| `/help` | See everything else |

The small phoenix in the corner shows what Anka is doing.

![The mascot's moods: idle, thinking, reading, searching, writing, running, planning, waiting, happy, sad](docs/assets/moods.png)

## Documentation

- [Usage guide](docs/usage.md): commands, keys, unattended work, settings, API
- [Roadmap](ROADMAP.md): what comes next, and when a step counts as done
- [Architecture](docs/architecture.md) and [known limits](docs/limits.md)
- [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

Anka Code is young: version 0.29 is an alpha. Use it in projects under version
control, and read its changes before you ship them.

## License

[MIT](LICENSE)
