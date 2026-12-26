# Architecture

How Anka Code is built, for people who want to change it. Code that no command or API
call reaches does not belong in the repository.

## Component map

| Package | Responsibility |
| --- | --- |
| `anka.cli` | Typer commands (`main.py`), the console (`shell.py`), slash commands (`commands.py`), languages (`language.py`, `languages/`), settings (`config/manager.py`), plugins, updates, and worktrees |
| `anka.cli.ui` | Input box, menus, live progress, and diffs; no decisions about work |
| `anka.agent` | The agent: loop (`engine.py`), tools (`tools.py`), prompts, permissions, hooks, MCP client (`mcp.py`), sub-agents, skills, specs, review, and the checks of its work |
| `anka.conversation` | Stored conversations (`session.py`), export, and the read-only project tools |
| `anka.gateway` | Provider selection (`router.py`), retries, fallback, usage metering and the usage ledger |
| `anka.models` | The model interface (`base.py`); `anka.models.adapters` has one module per provider, and `chat_format.py` for the neutral shape of calls and results |
| `anka.execution` | Sandbox and network proxy (`netproxy.py`), project copies, tests, restore points, the unattended task (`autonomous.py`), and the worker |
| `anka.kernel` | Durable SQLite task queue (`store.py`) shared by the CLI, worker, and API, and the schedule of repeated tasks (`schedule.py`) |
| `anka.workspace`, `anka.workspace_index` | Path rules and atomic writes used by every writer; the list of project files |
| `anka.tools` | Built-in tools, such as the Git tool (`builtin/git.py`), which only accepts options known to be read-only |
| `anka.protocols` | The message values that the model adapters receive |
| `anka.desktop` | Anka Desktop (`anka desktop`): the window, its page, the copies of jobs, and the review of a change; each project runs an `anka acp` engine |
| `anka.screen` | The read-only page of `anka screen`: the live state, the queue, specs, changes, and sessions |
| `anka.api` | Optional FastAPI task submission and status endpoints (`server.py`) |
| `anka.observability` | Metrics exposed by the API |
| `anka.bench`, `anka.bench_task`, `anka.bench_tasks`, `anka.bench_hard`, `anka.bench_hard_more` | `anka bench` and its tasks |
| `anka.github`, `anka.review_pr`, `anka.pull_comments` | `anka issue`, `anka review`, and `anka comments` with GitHub |

## Agent flow

`anka/agent` holds the loop (`Agent` in `engine.py`) and knows nothing about terminals. It
reports to an `AgentEvents` object (`events.py`), which the console implements as `AgentView`
(`cli/ui/agent_view.py`).

1. `Agent.run` adds the request to the conversation and asks the model, passing
   the tools in the provider's native format. `chat_format.py` defines the
   neutral shape of calls and results. Models without tool calling get a
   plain-text protocol instead, chosen when the provider rejects tools.
2. `Toolbox` (`tools.py`) runs the calls. Edits replace exact text; whole files can only be
   overwritten after reading them. Problems are returned as text, so the model
   can correct itself.
   `hooks.py` asks the user's own commands before and after each call.
3. `run_command` has three access levels. `read` and `write` run in the sandbox;
   `full` runs outside it and always needs an approval or a rule in
   `Permissions` (`permissions.py`, `policy.py`). Files changed by commands are recorded like edits.
4. When the model is done and files changed, formatters run, then linters
   (`agent/lint.py`), whose old findings are left out. After that, `WorkspaceValidator`
   (`execution/validation.py`) tests a copy.
   Failures go back to the model at most `max_repairs` times, unless the tests
   already failed with the original files.
5. `agent/checks.py` looks for what passing tests do not show. Changed tests also run on
   the old code, where they should fail. In `execution/`, `behaviour.py` runs the same calls on
   the old and the new code, `untested.py` follows which new lines run, and
   `boundaries.py` turns limits in them the other way. The optional second look
   compares the patch with the request. Each finding goes to the model once.
6. `RollingCheckpoint` (`execution/checkpoint.py`) collects everything the turn changed, so
   `/undo` reverts it as a whole, also after an interruption.

The conversation only grows at its end: some providers sign reasoning together
with everything before it and reject edited histories. Changes of mode or
undone work are therefore told in new messages. For all other models,
`Agent._to_send` leaves out the content of long tool results older than ten steps,
in portions, so that the provider's cache keeps working. When the context is 70% full,
`Agent.compact` replaces the whole conversation by a summary.

`Screen` (`cli/ui/screen.py`) keeps one prompt_toolkit application open for the whole session and
prints everything else above it through `ScreenWriter`. Colors are read from
`LOOK` (`cli/ui/palette.py`) at drawing time, so a palette can change while running.
`cli/ui/mascot.py` holds the pictures; `AgentView.current_mood` picks one.

## Task flow

`anka run`, `anka work`, `/work`, and the API have nobody to answer questions
while they work. `AutonomousExecutor` (`execution/autonomous.py`) therefore gives the agent a copy:

1. `WorkspaceCopy` (`execution/workspace_copy.py`) copies the files Git does not ignore, links installed
   dependencies (read-only in the sandbox), and starts a new Git repository, so
   that ignore rules and diffs work without touching the real one.
2. The agent works there in the mode `unattended`: edits need no approval, and
   whatever would need one is refused. `cli/ui/task_view.py` prints the steps.
3. `WorkspaceCopy.changes` compares the copy with what was copied. It does not
   rely on what the agent reports.
4. `WorkspaceValidator` tests the change against the real project. Failures go
   back to the same conversation at most `max_repairs` times.
5. Changed tests are tried on the old code. If tests or their settings changed, the original ones have to pass as well.
6. Safe mode asks. Unattended runs stop here unless the tests passed.
7. If this fails and `unattended.attempts` allows it, the task starts over with a
   new copy. Tasks that run side by side share a `Lane` (`execution/lane.py`): only one at a time copies
   the project or writes to it, and a change is tested again when another one was
   applied since its copy was made.
8. Files changed in the meantime are rejected. The rest is written through a
   `RollingCheckpoint`, and all of it is rolled back if one file fails.

## Finding the way

`agent/symbols.py` knows what each file defines: Python through its syntax tree, other
languages through patterns. The tool `code_map` answers from it where something is
defined and used, what is in a file, and which definitions most files refer to. A file
is read again only after it changed.

`agent/specialists.py` finds the user's own agents. They run like research helpers
(`Agent._help`): in mode `research`, with reading tools and read-only commands.

`execution/toolchains.py` knows how languages run their tests in the sandbox: where
downloaded packages are, and where build results may go
(`~/.cache/anka/builds/`, one folder per project, dropped after 30 days without use).

`github.py` turns an issue into a pull request in a separate Git worktree.
`cli/together.py` tries copies on one result and brings them in through a checkpoint.
`kernel/schedule.py` computes when repeated tasks are due; `TaskWorker` (`execution/worker.py`) queues them.

## Benchmark

`anka bench` (`anka/bench.py`) runs `AutonomousExecutor` on the projects in
`anka/bench_tasks.py`, with the harder ones in `bench_hard.py` and `bench_hard_more.py`. Hidden tests decide, or, when the task is to write tests, broken
versions of the code that these tests have to notice. `test_bench.py` proves for
every task that a right solution passes and the starting point does not.

## Trust boundaries

```mermaid
flowchart LR
    U["Developer"] --> C["CLI"]
    C --> R["Workspace reader"]
    R --> M["Model provider"]
    M --> V["Tests on a copy"]
    V --> A{"Approval"}
    A -->|Approved| W["Atomic writer"]
    A -->|Rejected| N["No changes"]
```

- Repository content sent to a provider is bounded, but it may still contain
  sensitive source code. The developer chooses and configures that provider.
- Generated paths must be relative to the selected workspace.
- `.git` and `.anka` paths are protected.
- Commands run in a sandbox; anything beyond it needs an approval or a stored rule.
- Model servers and MCP servers are read from the global settings only. A repository must
  not choose where code is sent or which programs start.
- The API requires a bearer token, and `auto_apply=true` an operator setting.

## State and storage

- Global configuration: `~/.anka/anka.yaml`
- Workspace configuration: `<workspace>/.anka.yaml`
- Credentials fallback: `~/.anka/credentials.json`
- Conversation sessions: `~/.anka/sessions/*.json`
- Colors, mascot, and language: `~/.anka/look.json`, `~/.anka/language`
- Task queue: `~/.anka/tasks.db`
- Restore points: `~/.anka/checkpoints/`
- Console history: `~/.anka/history`
- The last `anka run` tasks, for `--continue`: `~/.anka/last-tasks/`
- Model usage, one file per month: `~/.anka/usage/`
- MCP sign-ins: `~/.anka/mcp-sign-ins/`
- Plugins: `~/.anka/plugins/`
- Worktrees of consoles: `$XDG_DATA_HOME/anka/worktrees` (or `%LOCALAPPDATA%\anka\worktrees`)
- Build results of the sandbox: `$XDG_CACHE_HOME/anka/builds/` (`~/.cache` by default)

`ANKA_CONFIG_DIR` replaces the global `~/.anka` root. Credentials and sessions
must never be committed to a repository.

## Performance constraints

- Repository discovery is capped at 20,000 paths, of which 60 are listed to the model.
- Files are read in parts, and tool results are capped at 16,000 characters.
- A project copy is capped at 500 MB, the changes of one task at 50 MB.
- Model requests use bounded retries and exponential backoff.
- One request takes at most 80 steps; the conversation is summarized at 70%
  of the model's context.
- Credential file contents are loaded once per credential resolution pass.

## Texts

English texts are written in the code and are the keys of the translations: Turkish in
`anka/cli/language.py`, the others in `anka/cli/languages/<code>.json`. Pass every text
the console shows through `t()`; a test fails when a translation is missing. Texts for
the model stay English. For a new language, add its file and its name in `LANGUAGES`.
