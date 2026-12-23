# Technical Review

Review date: 2026-07-27, updated 2026-12-23  
Scope: CLI, API, provider gateway, generation pipeline, workspace execution,
security boundaries, packaging, tests, and documentation.

## Executive assessment

Anka can run queued work without supervision on a machine its owner controls:
changes are tested in a sandbox, repaired a bounded number of times, applied
only when tests pass, and can be undone. It is still not ready for untrusted or
multi-user deployment: one API token grants access to one workspace, and Linux
isolation has not been exercised in CI.

## Open findings

| Priority | Finding | Required action |
| --- | --- | --- |
| P1 | The Linux (`bwrap`) sandbox is implemented but was only tested on macOS; the escape tests skip where no sandbox works | Run `tests/unit/test_isolation.py` on Linux in CI with bubblewrap installed |
| P1 | A change is as good as the project's tests; untested behavior is not checked | Report coverage of changed lines and flag uncovered ones in the approval view |
| P1 | The API has a single token and a single workspace | Add per-user credentials, authorization, and time-based rate limits before any shared deployment |
| P2 | Files are regenerated whole and are limited to 60,000 characters | Support validated partial edits |
| P2 | At most five files change per task, chosen before any code is read in full | Let the planner read files through the workspace tools |
| P2 | Provider responses are not streamed | Add capability-checked streaming |
| P2 | `ProcessManager` is no longer used by the CLI or the API | Remove it with its tests and benchmark, or give it an owner |
| P2 | There is no release workflow or compatibility policy | Add versioning rules, changelog, and signed artifacts |

## Resolved in the unattended-execution work (2026-12-23)

- **Data loss:** files over 4,000 characters were rewritten from a clipped copy.
  The full current file is now sent, and truncated model output is rejected.
- **Test suite touched real credentials:** tests read provider keys from the
  environment and wrote dummy keys to the OS keyring. They are now isolated.
- API authentication, a pending-task limit, and operator opt-in for `auto_apply`.
- Sandboxed validation before approval, bounded repair, and refusal to apply
  unattended changes that fail, are untested, or only pass with altered tests.
- Stale-write rejection, restore points, and `undo`.
- One metered gateway per task: budgets, status, and metrics share its numbers.
- A durable queue with cancellation, crash recovery, and idempotency keys.
- Typed provider errors, `Retry-After`, and no retries of permanent failures.
- Case-insensitive and nested protection of `.git`, `.anka`, and `.anka.yaml`.
- The read-only Git tool accepted options that write files, such as `--output`.
- Questions such as "Python nedir?" no longer start a code change.
- Retired Claude model IDs were replaced with current ones.

## Resolved in the product-foundation cleanup

- Removed disconnected benchmark, compiler, evolution, memory, orchestration,
  speculative-routing, and duplicate intent subsystems.
- Removed simulated benchmark output, hard-coded capability counts, and
  artificial word-by-word response delays.
- Consolidated provider routing and conversation persistence around the real
  CLI/API execution path.
- Added bounded deterministic repository discovery, protected paths,
  transactional writes, and explicit approval input handling.
- Replaced legacy packaging with `pyproject.toml`, removed the unused NumPy
  dependency, and added lint, formatting, and test gates to CI.
- Replaced fragmented and aspirational documentation with a professional
  README, architecture boundary document, security policy, and contribution
  guide.
- Replaced the plain prompt loop with a terminal composer that has an Anka
  wordmark, visible beam cursor, multiline input, file/command completion,
  Plan/Act controls, and truthful runtime state.
- Replaced the deprecated OpenRouter auto route with the free router for
  OpenRouter-default sessions, added throughput preference, and separated
  low-latency chat requests from resilient code-generation requests.

## Architecture rule

New packages should enter the repository only when they are connected to a
documented product path, have an owner and failure model, and include contract
tests. Experimental work should remain behind an explicit feature boundary
until it satisfies those conditions.
