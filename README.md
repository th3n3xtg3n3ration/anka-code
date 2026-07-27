# Anka AI OS

Anka is a repository-aware coding agent with a terminal-first interface. It
inspects a workspace, plans a bounded set of file changes, asks for approval,
and applies the approved batch atomically.

> **Status:** Alpha. Anka is suitable for evaluation in version-controlled
> workspaces. Review every proposed change before using it in production.

## Why Anka

- **Repository aware:** sends a bounded file tree, Git summary, README excerpt,
  and relevant source snippets to the model.
- **Safe by default:** generated paths cannot escape the workspace; `.git` and
  `.anka` are protected.
- **Explicit approval:** Safe mode does not modify files until the user accepts
  the proposed change set.
- **Atomic writes:** a failed batch is rolled back instead of leaving a
  partially modified repository.
- **Provider independent:** supports Anthropic, OpenAI, OpenRouter, DeepSeek,
  Gemini, and a local Ollama endpoint.
- **Terminal-native workflow:** blinking cursor, multiline editing, command and
  file completion, Plan/Act switching, and a live workspace status bar.
- **Responsive chat path:** common greetings are local; remote chat uses a
  short, single-attempt latency policy that cannot silently expand into minutes.
- **Honest output:** reports what was planned and written without claiming that
  tests or commands ran when they did not.

## Quick start

Anka requires Python 3.9 or newer.

```bash
git clone https://github.com/th3n3xtg3n3ration/Anka-AI-OS.git
cd Anka-AI-OS

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Configure a provider:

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

## Task lifecycle

```mermaid
flowchart TD
    A["Inspect workspace"] --> B["Analyze request"]
    B --> C["Plan file changes"]
    C --> D["Generate and validate files"]
    D --> E{"Approved?"}
    E -->|Yes| F["Apply atomic batch"]
    E -->|No| G["Leave workspace unchanged"]
```

Anka currently generates complete file contents, not line-oriented diffs. An
existing target is labeled as an update; a new target is labeled as a create.

## CLI

| Command | Purpose |
| --- | --- |
| `anka` | Start the interactive shell |
| `anka shell` | Start the interactive shell explicitly |
| `anka run "<task>"` | Plan and execute one repository task |
| `anka login --provider <name>` | Store provider configuration securely |
| `anka config` | Inspect resolved configuration without revealing secrets |
| `anka status` | Show workspace and active-model status |
| `anka doctor` | Check Python, Git, workspace, and provider readiness |

### Interactive composer

The shell uses a terminal-native composer instead of a sequence of plain
`input()` prompts:

| Input | Action |
| --- | --- |
| `/` or `Ctrl+P` | Complete shell commands |
| `@path` | Complete and prioritize a workspace file in task context |
| `Tab` | Switch between Plan and Act modes |
| `Shift+Tab` | Switch between Safe and Autonomous approval |
| `Esc+Enter` or `Ctrl+J` | Insert a newline |
| `Enter` | Submit the request |
| `Ctrl+C` | Clear the draft; press again on an empty draft to interrupt |
| `Ctrl+D` | Exit from an empty draft |

Interactive commands include `/help`, `/model`, `/models`, `/plan`, `/act`,
`/tools`, `/config`, `/status`, `/processes`, `/events`, `/mode`, `/clear`, and
`/exit`.

### Approval modes

- **Safe:** displays the plan and requires confirmation before writing.
- **Autonomous:** applies a valid generated batch without confirmation. Use
  only in an isolated, version-controlled workspace.
- **PlanOnly:** used by the API when `auto_apply` is false; no files are
  changed.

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

Set `ANKA_MODEL` to select a supported model for a new shell session, or use
`/model <model-id>` for a session-only override. With OpenRouter credentials
and no override, Anka uses `openrouter/free` and asks OpenRouter to prioritize
provider throughput. Free capacity is shared and can still be slow or
temporarily unavailable.

Conversational requests use one provider attempt with a 25-second timeout.
Repository generation keeps the gateway's retry and fallback policy because a
partially planned code task benefits from resilience. Short greetings such as
`selam` and `hello` are answered locally without a provider request.

When available, Anka reads secrets from the operating-system keyring. Its
fallback credential file is stored outside the repository with `0600`
permissions on POSIX systems.

## Optional REST API

Install the API dependencies:

```bash
python -m pip install -e ".[api]"
uvicorn anka.api.server:app --host 127.0.0.1 --port 8000
```

Submit a plan-only task:

```bash
curl -X POST http://127.0.0.1:8000/v1/tasks/submit \
  -H "Content-Type: application/json" \
  -d '{
    "task_description": "Review the scheduler",
    "budget_usd": 5,
    "auto_apply": false
  }'
```

Do not expose the API publicly without adding authentication, authorization,
rate limiting, and workspace isolation.

## Architecture

The production path is intentionally compact:

```text
CLI / API
  ├── intent routing
  ├── bounded repository context
  ├── provider gateway
  ├── generation and validation pipeline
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
