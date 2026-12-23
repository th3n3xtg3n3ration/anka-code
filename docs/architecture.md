# Architecture

How Anka Code is built, for people who want to change it. Code that no command or API
call reaches does not belong in the repository.

## Component map

| Package | Responsibility |
| --- | --- |
| `anka.cli` | Typer commands, the console, its two languages, and settings |
| `anka.agent` | The console's agent: loop, tools, prompts, and permissions |
| `anka.context` | Bounded, deterministic repository inspection |
| `anka.conversation` | Stored conversations and the read-only project tools |
| `anka.gateway` | Provider selection, retries, and fallback |
| `anka.models.adapters` | Provider-specific HTTP request and response mapping |
| `anka.generation` | Request analysis, file planning, generation, and syntax validation |
| `anka.execution` | Sandbox, validation, repair, approval, restore points, and the unattended worker |
| `anka.cli.ui` | Input box, menus, live progress, and diffs; no decisions about work |
| `anka.kernel.store` | Durable SQLite task queue shared by the CLI, worker, and API |
| `anka.workspace` | Path rules and atomic writes used by every writer |
| `anka.tools` | The Git tool, which only accepts options known to be read-only |
| `anka.api` | Optional FastAPI task submission and status endpoints |
| `anka.observability` | Metrics exposed by the API |

## Repository task flow

1. `WorkspaceContextBuilder` prefers `git ls-files` and falls back to a bounded
   directory walk.
2. `IntentAnalyzer` plans the change and its files in one request.
3. `FileTreeGenerator` asks for the files separately only when that plan has none.
4. `SingleFileCodeGenerator` generates each file with bounded repository and
   previously generated context.
5. `CodeReviewer` validates supported source formats. A failed validation gets
   one correction attempt.
6. `WorkspaceValidator` applies the change to a copy of the workspace and runs
   the tests there through `run_isolated`. Failures are sent back to the model at
   most `max_repairs` times; existing test files are never part of a repair.
7. Safe mode waits for approval. Unattended runs stop here unless tests passed,
   including the original versions of any rewritten tests.
8. Files changed since they were read are rejected. `CheckpointStore` saves the
   originals, then the batch is written atomically and rolled back on failure.

Task-mentioned `@path` files are moved to the front of the bounded context
without allowing arbitrary path reads.

## Agent flow (interactive console)

`anka/agent` holds the loop and knows nothing about terminals. It reports to an
`AgentEvents` object, which the console implements as `AgentView`.

1. `Agent.run` adds the request to the conversation and asks the model, passing
   the tools in the provider's native format. `chat_format.py` defines the
   neutral shape of calls and results. Models without tool calling get a
   plain-text protocol instead, chosen when the provider rejects tools.
2. `Toolbox` runs the calls. Edits replace exact text; whole files can only be
   overwritten after reading them. Problems are returned as text, so the model
   can correct itself.
3. `run_command` has three access levels. `read` and `write` run in the sandbox;
   `full` runs outside it and always needs an approval or a rule in
   `Permissions`. Files changed by commands are recorded like edits.
4. When the model is done and files changed, `WorkspaceValidator` tests a copy.
   Failures go back to the model at most `max_repairs` times, unless the tests
   already failed with the original files.
5. `RollingCheckpoint` collects everything the turn changed, so `/undo` reverts
   it as a whole, also after an interruption.

The conversation only grows at its end: some providers sign reasoning together
with everything before it and reject edited histories. Changes of mode or
undone work are therefore told in new messages. When the context is 70% full,
`Agent.compact` replaces the whole conversation by a summary.

`Screen` keeps one prompt_toolkit application open for the whole session and
prints everything else above it through `ScreenWriter`. Colors are read from
`LOOK` (`palette.py`) at drawing time, so a palette can change while running.
`mascot.py` holds the pictures; `AgentView.current_mood` picks one.

`anka run`, the API, and the unattended queue still use the repository task flow
above, which writes nothing until a complete change has been tested.

## Trust boundaries

```mermaid
flowchart LR
    U["Developer"] --> C["CLI"]
    C --> R["Workspace reader"]
    R --> M["Model provider"]
    M --> V["Validation"]
    V --> A{"Approval"}
    A -->|Approved| W["Atomic writer"]
    A -->|Rejected| N["No changes"]
```

- Repository content sent to a provider is bounded, but it may still contain
  sensitive source code. The developer chooses and configures that provider.
- Generated paths must be relative to the selected workspace.
- `.git` and `.anka` paths are protected.
- Commands run in a sandbox; anything beyond it needs an approval or a stored rule.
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

`ANKA_CONFIG_DIR` replaces the global `~/.anka` root. Credentials and sessions
must never be committed to a repository.

## Performance constraints

- Repository discovery is capped at 2,000 paths, of which 100 are listed to the model.
- Source snippets are capped per file and across the full prompt.
- `anka run` plans at most five files.
- Repository generation uses bounded retries and exponential backoff.
- One console request takes at most 80 steps; the conversation is summarized at 70%
  of the model's context.
- Credential file contents are loaded once per credential resolution pass.

## Texts

English texts are written in the code and are the keys of the Turkish ones in
`anka/cli/language.py`. Pass every text the console shows through `t()`; a test
fails when a translation is missing. Texts for the model stay English.
