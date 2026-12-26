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
python tools/check.py   # formatting, lint, the docs, and the tests of what changed
ruff check .
ruff format --check .
pytest
```

The short check is what to run while you work; the whole suite runs before a release. See
[TESTING.md](TESTING.md).

A change is not complete when it only produces plausible terminal output.
Tests must verify the underlying state or side effect.

## Product rules

- Do not claim a command, test, benchmark, or tool ran unless it actually ran.
- Do not add placeholder subsystems that are disconnected from the CLI or API.
- Keep model context bounded and avoid sending unrelated files.
- Keep commands in the sandbox unless the user allowed an exception.
- Keep user-facing texts short, and add their translations, Turkish included (see
  [architecture](docs/architecture.md#texts)).
- Avoid provider-specific logic outside the gateway and adapter packages.

## Pull requests

Include:

- what changed;
- why the change is needed;
- user and developer impact;
- security implications;
- commands used for validation.

Add a line to `CHANGELOG.md` for changes users notice, and update
`docs/architecture.md` for architectural ones.

## Releases

1. Set `__version__` in `anka/__init__.py`; the package takes it from there.
2. Give the version its date in `CHANGELOG.md`.
3. Merge to `main`, tag it `v<version>`, and use the changelog section as the
   release notes.
