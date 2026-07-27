# Anka AI OS

Anka AI OS is an autonomous software-engineering agent runtime with a CLI,
REST API, multi-provider model gateway, repository-aware generation pipeline,
kernel-style process management, and default-deny execution tools.

## Requirements

- Python 3.9 or newer
- At least one supported model provider, or a local Ollama server

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,api]"
```

Configure a provider without storing credentials in the repository:

```bash
anka login --provider openrouter
```

Credentials are stored under `~/.anka` by default. Set `ANKA_CONFIG_DIR` to
use a different configuration directory.

## CLI usage

Run a task against the current workspace:

```bash
anka run "Fix the scheduler and update its tests" \
  --root . \
  --budget 5 \
  --approval-mode Safe
```

`Safe` mode requires an explicit `Y` before files are changed. Generated paths
are restricted to the workspace, writes are atomic, and a failed patch batch is
rolled back. Use `Autonomous` only in an isolated workspace where automatic
application is intended.

## REST API

Start the optional FastAPI service:

```bash
uvicorn anka.api.server:app --host 127.0.0.1 --port 8000
```

Submit a plan-only task:

```bash
curl -X POST http://127.0.0.1:8000/v1/tasks/submit \
  -H "Content-Type: application/json" \
  -d '{"task_description":"Review the scheduler","budget_usd":5,"auto_apply":false}'
```

Set `auto_apply` to `true` only when the API process is running inside a
controlled workspace.

## Tests

```bash
python run_tests.py
```

The test suite does not require live provider credentials or network calls.

## Security

- Never commit `.anka/credentials.json`, `.env` files, private keys, or provider
  tokens.
- Terminal and Python execution tools are disabled by default and require
  explicit authorization in both the tool instance and security policy.
- Rotate any credential that has previously been included in an archive or
  commit, even if that repository is private.
