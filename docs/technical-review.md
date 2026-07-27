# Technical Review

Review date: 2026-07-27  
Scope: CLI, API, provider gateway, generation pipeline, workspace execution,
security boundaries, packaging, tests, and documentation.

## Executive assessment

Anka has a coherent local-first engineering assistant path and is suitable for
continued alpha development. The product is not ready for an untrusted or
multi-user deployment. Its strongest current properties are explicit approval,
bounded repository context, protected workspace paths, transactional writes,
and deterministic provider-stubbed tests.

The next milestone should focus on proving that generated changes are safe and
correct before expanding the feature surface. Public API deployment, automatic
application of changes, and claims of autonomous verification should remain out
of scope until the P0 controls below are complete.

## Priority findings

| Priority | Finding | Current evidence and risk | Required action | Exit criteria |
| --- | --- | --- | --- | --- |
| P0 | The REST API has no authentication or workspace isolation | `POST /v1/tasks/submit` can accept `auto_apply=true`; one process-wide executor writes to the configured root | Add authentication, authorization, rate limits, request quotas, and an allowlisted workspace resolver. Disable remote `auto_apply` until those controls are active | Unauthorized requests fail closed; each task is confined to an approved workspace; concurrent task and abuse tests pass |
| P0 | Generated code is syntax-checked but not executed or tested | `CodeReviewer` validates supported syntax, then approved content can be written | Run project-aware validation in a temporary isolated worktree before approval: formatter, static checks, tests, and build where detected. Enforce time, CPU, memory, network, and filesystem limits | The plan displays validation commands and results; failed validation blocks autonomous apply; timeout and escape tests pass |
| P1 | Existing-file updates are full replacements without optimistic concurrency | `PATCH_FILE` is named as a patch but the executor atomically replaces the complete file | Record the source hash used during generation and reject stale writes. Represent updates as validated diffs or explicitly rename the operation to replacement | A file changed after planning cannot be overwritten; diff previews are exact; rollback remains atomic |
| P1 | Budget and usage data do not flow through the whole task lifecycle | The pipeline tracks provider cost locally, while API completion metrics record zero tokens and zero cost | Return structured usage from every stage, aggregate it in the executor, persist it on the process, and export the same values to status and metrics | Budget decisions, task status, and Prometheus output agree in contract tests |
| P1 | Task state is process-local and disappears on restart | `ProcessManager` and API background tasks are in memory | Introduce a small durable task store with idempotency keys, timestamps, cancellation state, and restart recovery | Accepted tasks remain queryable after restart; duplicate submissions are controlled; cancellation is observable |
| P1 | Provider failure behavior is only partially normalized | Per-request timeout, retry, and fallback controls now prevent chat requests from multiplying into minute-long waits; provider-native streaming and typed rate-limit behavior remain absent | Add typed provider errors, `Retry-After` handling, cancellation propagation, and capability-checked streaming | Adapter contract tests cover timeout, rate limit, cancellation, malformed response, and streaming fallback |
| P2 | Repository context relevance is still shallow | Tracked files and explicit `@path` mentions are prioritized, but dependency neighbors and repository instructions are not ranked | Rank changed files, dependency neighbors, and repository instructions before generic files | Context-selection tests show relevant files retained under the global prompt budget |
| P2 | Browser opening is macOS-specific | The executor calls `open` when it generates `index.html` | Use a cross-platform launcher behind an explicit setting and report launch failures without hiding them | macOS, Linux, Windows, and disabled-launch tests pass |
| P2 | Release governance is not yet defined | Packaging and CI exist, but there is no release workflow or compatibility policy | Add semantic versioning rules, changelog automation, signed release artifacts, and a supported Python/provider matrix | A tagged release is built from CI with checksums and documented upgrade notes |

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

## Recommended delivery sequence

### Phase 1 — safe verification

1. Lock the API to authenticated, authorized, allowlisted workspaces.
2. Add isolated pre-apply validation and surface results in the approval view.
3. Add source hashes and stale-write rejection for existing files.

### Phase 2 — accountable execution

1. Propagate tokens, cost, timing, and provider identity through every stage.
2. Persist task lifecycle state and add cancellation/recovery behavior.
3. Normalize provider timeouts, rate limits, retries, and error reporting.

### Phase 3 — product maturity

1. Add native streaming without reintroducing duplicate terminal output.
2. Improve context relevance within the existing hard prompt limits.
3. Establish cross-platform integration tests and a signed release process.

## Architecture rule

New packages should enter the repository only when they are connected to a
documented product path, have an owner and failure model, and include contract
tests. Experimental work should remain behind an explicit feature boundary
until it satisfies those conditions.
