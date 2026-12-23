# Changelog

Versions follow [Semantic Versioning](https://semver.org). Until 1.0, a new minor
version may change commands and settings; the changes are listed here.

## 0.2.0 (2026-12-24)

- `anka run`, `anka work`, `/work`, and the API now work step by step like the
  console: they search, edit in small steps, run commands, and correct
  themselves. The limits of five files and 60,000 characters per file are gone.
- They do so on a copy. Your project changes only at the end, as a whole, and
  under the same conditions as before.
- Tasks can delete files, and `anka undo` brings them back.
- `anka run` also answers questions about a project.
- `anka work` refuses changes that pass only because test settings such as
  `conftest.py` or `pytest.ini` were changed.
- Task results in the API and `anka queue show` contain what the model said.

## 0.1.0 (2026-12-24)

The first release of Anka Code.

- A console agent that searches, reads, edits, runs commands, and corrects
  itself, and that you can steer while it works.
- Edits are shown as a diff and wait for approval; modes for editing freely and
  for planning only.
- Commands run in a sandbox without network, credentials, or access outside the
  project. Exceptions are asked for one by one.
- The project's tests run on a copy after a change, and failures are repaired.
- `/undo` and `anka undo` revert a request as a whole.
- `anka queue` and `anka work` run tasks unattended and apply only changes whose
  tests pass.
- Anthropic, OpenAI, Gemini, DeepSeek, OpenRouter, and local Ollama models.
- An animated mascot, four color palettes, and a console in English and Turkish.
- An optional REST API for one workspace.
