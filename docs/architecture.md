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
| `anka.conversation` | Persists multi-turn chat sessions outside the workspace |
| `anka.gateway` | Provider selection, retries, and fallback |
| `anka.models.adapters` | Provider-specific HTTP request and response mapping |
| `anka.generation` | Request analysis, file planning, generation, and syntax validation |
| `anka.execution` | Approval and transactional workspace changes |
| `anka.kernel.process` | In-memory task lifecycle used by the CLI and API |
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
6. `AutonomousExecutor` presents the plan. Safe mode waits for explicit
   approval.
7. Approved files are written through temporary files and atomic replacement.
   If any write fails, the entire batch is restored.

Task-mentioned `@path` files are moved to the front of the bounded context
without allowing arbitrary path reads.

## Interactive chat flow

1. `TerminalComposer` owns multiline editing, history, completion, the blinking
   cursor, keyboard modes, and the bottom status bar.
2. `IntentRouter` classifies input locally as chat or coding work.
3. Common greetings are answered locally.
4. Other chat turns use a dedicated latency profile: one attempt, no provider
   fallback, 25-second timeout, 512 output tokens, and bounded history.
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
- API `auto_apply=true` bypasses interactive approval and therefore requires
  external authentication and workspace isolation.

## State and storage

- Global configuration: `~/.anka/anka.yaml`
- Workspace configuration: `<workspace>/.anka.yaml`
- Credentials fallback: `~/.anka/credentials.json`
- Conversation sessions: `~/.anka/sessions/*.json`

`ANKA_CONFIG_DIR` replaces the global `~/.anka` root. Credentials and sessions
must never be committed to a repository.

## Performance constraints

- Repository discovery is capped at 100 paths and four directory levels.
- Source snippets are capped per file and across the full prompt.
- Generated output is limited to five files per plan.
- Repository generation uses bounded retries and exponential backoff.
- Chat calls use one provider attempt and a 25-second timeout.
- Chat history is capped at six turns and 12,000 characters.
- Credential file contents are loaded once per credential resolution pass.

These limits protect CLI responsiveness and prevent unbounded prompt growth.
