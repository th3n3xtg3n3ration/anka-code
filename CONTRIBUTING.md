# Contributing

## Development setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,api]"
```

## Change workflow

1. Start from the latest `main`.
2. Keep each branch focused on one product or engineering outcome.
3. Add or update tests for behavior changes.
4. Run all quality checks locally.
5. Open a draft pull request and describe the reason, impact, and validation.

## Quality gates

```bash
ruff check .
ruff format --check .
pytest
```

A change is not complete when it only produces plausible terminal output.
Tests must verify the underlying state or side effect.

## Product rules

- Do not claim a command, test, benchmark, or tool ran unless it actually ran.
- Do not add placeholder subsystems that are disconnected from the CLI or API.
- Keep model context bounded and avoid sending unrelated files.
- Preserve default-deny behavior for executable tools.
- Keep user-facing output concise and stable enough for terminal snapshots.
- Avoid provider-specific logic outside the gateway and adapter packages.

## Pull requests

Include:

- what changed;
- why the change is needed;
- user and developer impact;
- security implications;
- commands used for validation.

Large architectural changes should update `docs/architecture.md`.
