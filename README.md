# Anka AI OS

Anka is a repository-aware coding agent with a terminal-first interface. It
inspects a workspace, plans a bounded set of file changes, asks for approval,
and applies the approved batch atomically.

> **Status:** Alpha. Anka is suitable for evaluation in version-controlled
> workspaces. Review every proposed change before using it in production.

## Why Anka

- **Works unattended:** queue tasks, run `anka work`, and come back to changes
  whose tests passed.
- **Tests before writing:** every change is applied to a copy and tested in a
  sandbox without network or credentials. Failures go back to the model.
- **Reversible:** `anka undo` restores the files a task changed.
- **Explicit approval:** in Safe mode you see the diff and the test result, and
  nothing is written until you accept.
- **Repository aware:** the console answers questions by reading, searching, and
  diffing your project.
- **Atomic writes:** a failed batch is rolled back, and files edited while a task
  was running are never overwritten.
- **Provider independent:** Anthropic, OpenAI, OpenRouter, DeepSeek, Gemini, and
  local models through Ollama.

## Quick start

Anka requires Python 3.9 or newer.

```bash
git clone https://github.com/th3n3xtg3n3ration/Anka-AI-OS.git
cd Anka-AI-OS

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Configure a provider, or skip this step if Ollama is running with a model
installed:

```bash
anka login --provider openrouter
```

Start the interactive shell:

```bash
anka
```

Or run one task against a specific workspace:

```bash
anka run "Fix the scheduler and update its tests" \
  --root . \
  --budget 5 \
  --approval-mode Safe
```

## Working without you

```bash
anka queue add "Handle empty input in the parser and add a test"
anka queue add "Fix the date formatting bug in reports.py"
anka work --total-budget 10
```

`anka work` runs tasks one after another and exits when the queue is empty;
`--watch` keeps it waiting for more. It never asks questions, so it is stricter
than Safe mode. A change is applied only if:

- the project's tests ran and passed (`--allow-untested` lifts this for projects
  without tests);
- the original versions of any rewritten tests pass too;
- no affected file was edited in the meantime;
- the task and total budgets were respected.

Tasks survive restarts. If a worker crashes, its task is retried once.

## Task lifecycle

```mermaid
flowchart TD
    A["Inspect workspace"] --> B["Plan files"]
    B --> C["Generate files"]
    C --> D["Test a copy in the sandbox"]
    D -->|Failed| R["Repair, at most twice"]
    R --> D
    D -->|Passed| E{"Approved?"}
    E -->|Yes| F["Save restore point and apply"]
    E -->|No| G["Leave workspace unchanged"]
```

Python tests (pytest) and `npm test` are detected automatically. For anything
else, set the commands in `.anka.yaml`:

```yaml
validation:
  commands: ["go test ./..."]
  timeout_seconds: 300
  max_repairs: 2
```

The sandbox uses `sandbox-exec` on macOS and `bwrap` (bubblewrap) on Linux.
Without either, generated code is never executed and changes are marked as not
tested. Tests that need the network fail inside it.

## CLI

| Command | Purpose |
| --- | --- |
| `anka` | Start the interactive console |
| `anka run "<task>"` | Run one task (`--model`, `--budget`, `--approval-mode`) |
| `anka queue add\|list\|show\|cancel` | Manage unattended tasks |
| `anka work` | Run queued tasks without questions |
| `anka undo` | Revert the last applied task |
| `anka login --provider <name>` | Store a provider key |
| `anka config` / `status` / `doctor` | Inspect the installation |

### Console

Type a question or describe a change; Anka decides which it is. `/ask` and
`/task` override that decision.

| Input | Action |
| --- | --- |
| `/` or `Ctrl+P` | Command menu |
| `@path` | Mention a file |
| `!command` | Run a shell command yourself |
| `Tab` | Switch between Plan and Act, or complete |
| `Shift+Tab` | Switch between Safe and Autonomous |
| `Ctrl+J` or `Esc Enter` | New line |
| `Ctrl+C` | Clear the draft, or stop the current work |
| `Ctrl+D` | Leave |

`/help` lists every command, including `/diff`, `/test`, `/undo`, `/queue`,
`/work`, `/models`, `/sessions`, and `/usage`.

### Approval modes

- **Safe:** shows the diff and test result, then asks.
- **Autonomous:** applies without asking unless tests fail.
- **PlanOnly:** used by the API when `auto_apply` is false; nothing is written.

## Configuration and credentials

Configuration is resolved from:

1. `~/.anka/anka.yaml`
2. `<workspace>/.anka.yaml`

Set `ANKA_CONFIG_DIR` to move global configuration and sessions elsewhere.
Provider environment variables take precedence over stored values:

- `ANTHROPIC_API_KEY`
- `OPENAI_API_KEY`
- `OPENROUTER_API_KEY`
- `DEEPSEEK_API_KEY`
- `GEMINI_API_KEY`
- `OLLAMA_HOST`

Set `ANKA_MODEL`, pass `--model`, or use `/model <model-id>` to choose a model.
Otherwise Anka uses the first configured provider, then the most recently
updated local Ollama model. `openrouter/free` capacity is shared and can be slow
or unavailable.

Conversations use one provider attempt. Tasks retry transient errors, respect
`Retry-After`, and fall back to other configured providers. Greetings are
answered locally.

When available, Anka reads secrets from the operating-system keyring. Its
fallback credential file is stored outside the repository with `0600`
permissions on POSIX systems.

## Optional REST API

Install the API dependencies:

```bash
python -m pip install -e ".[api]"
export ANKA_API_TOKEN="$(openssl rand -hex 32)"
uvicorn anka.api.server:app --host 127.0.0.1 --port 8000
```

Submit a plan-only task:

```bash
curl -X POST http://127.0.0.1:8000/v1/tasks/submit \
  -H "Authorization: Bearer $ANKA_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "task_description": "Review the scheduler",
    "budget_usd": 5,
    "auto_apply": false
  }'
```

Query `/v1/tasks/<task_id>` for the result and post to
`/v1/tasks/<task_id>/cancel` to stop it. Without `ANKA_API_TOKEN` every `/v1`
endpoint refuses requests. `auto_apply` additionally requires the operator to set
`ANKA_API_ALLOW_AUTO_APPLY=1`.

The API serves one workspace with one token. Do not expose it publicly.

## Architecture

The production path is intentionally compact:

```text
CLI / API
  ├── intent routing
  ├── bounded repository context
  ├── provider gateway
  ├── generation pipeline
  ├── sandboxed tests and repair
  └── transactional workspace writer
```

See [docs/architecture.md](docs/architecture.md) for component boundaries and
data flow, [docs/technical-review.md](docs/technical-review.md) for prioritized
engineering risks, and [SECURITY.md](SECURITY.md) for trust assumptions.

## Development

```bash
python -m pip install -e ".[dev,api]"
ruff check .
ruff format --check .
pytest
```

The test suite uses deterministic provider stubs and does not require live API
credentials or network access.

For a local process-manager microbenchmark:

```bash
python benchmarks/bench_process.py
```

## Current boundaries

- Model responses are retrieved as complete responses; provider-native token
  streaming is not yet exposed by the gateway.
- The default task path validates generated syntax but does not automatically
  execute generated code or its test suite.
- The REST API has no built-in authentication and should remain bound to a
  trusted local interface.

These constraints are deliberate and documented so the CLI never implies that
an action occurred when it did not.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a change. Security issues
should follow [SECURITY.md](SECURITY.md).

## License

MIT
