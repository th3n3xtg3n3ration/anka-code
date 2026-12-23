# Architecture

This document describes the code that participates in Anka's current CLI and
API execution paths. Experimental subsystems that are not connected to those
paths are intentionally kept out of the repository.

## Component map

| Package | Responsibility |
| --- | --- |
| `anka.cli` | Typer commands, interactive shell, terminal composer, and rendering |
| `anka.context` | Bounded, deterministic repository inspection |
| `anka.intent` | Routes interactive input to chat or coding execution |
| `anka.conversation` | Chat sessions and the read-only project tools models can call |
| `anka.gateway` | Provider selection, retries, and fallback |
| `anka.models.adapters` | Provider-specific HTTP request and response mapping |
| `anka.generation` | Request analysis, file planning, generation, and syntax validation |
| `anka.execution` | Sandbox, validation, repair, approval, restore points, and the unattended worker |
| `anka.kernel.store` | Durable SQLite task queue shared by the CLI, worker, and API |
| `anka.workspace` | Path rules and atomic writes used by every writer |
| `anka.tools` | Default-deny filesystem, Git, terminal, and Python tools |
| `anka.api` | Optional FastAPI task submission and status endpoints |
| `anka.observability` | Metrics exposed by the API |

## Repository task flow

1. `WorkspaceContextBuilder` prefers `git ls-files` and falls back to a bounded
   directory walk.
2. `IntentAnalyzer` asks the configured provider for a structured project
   specification.
3. `FileTreeGenerator` requests one to five required file paths.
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

## Interactive chat flow

1. `TerminalComposer` owns multiline editing, history, completion, the blinking
   cursor, keyboard modes, and the bottom status bar.
2. `IntentRouter` classifies input locally as chat or coding work.
3. Common greetings are answered locally.
4. Other turns use one attempt and no provider fallback. The model may call up to
   six read-only tools through a plain-text protocol; Git-ignored and
   secret-looking files are never returned.
5. OpenRouter sessions default to `openrouter/free` with throughput-prioritized
   provider selection. The selected model identity is recorded on the turn.

The chat latency profile is deliberately separate from repository generation,
which retains retries and configured-provider fallback.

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
- Terminal and Python tools are disabled unless both the tool instance and
  security policy explicitly allow execution.
- The API requires a bearer token, and `auto_apply=true` an operator setting.

## State and storage

- Global configuration: `~/.anka/anka.yaml`
- Workspace configuration: `<workspace>/.anka.yaml`
- Credentials fallback: `~/.anka/credentials.json`
- Conversation sessions: `~/.anka/sessions/*.json`
- Task queue: `~/.anka/tasks.db`
- Restore points: `~/.anka/checkpoints/`
- Console history: `~/.anka/history`

`ANKA_CONFIG_DIR` replaces the global `~/.anka` root. Credentials and sessions
must never be committed to a repository.

## Performance constraints

- Repository discovery is capped at 2,000 paths, of which 100 are listed to the model.
- Source snippets are capped per file and across the full prompt.
- Generated output is limited to five files per plan.
- Repository generation uses bounded retries and exponential backoff.
- Chat calls use one provider attempt and a 60-second timeout (180 for local models).
- Chat history is capped at six turns and 12,000 characters.
- Credential file contents are loaded once per credential resolution pass.

These limits protect CLI responsiveness and prevent unbounded prompt growth.
