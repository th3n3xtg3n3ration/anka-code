# Security policy

## Supported versions

Anka is currently in alpha. Security fixes are applied to the latest `main`
branch; no long-term support branches are maintained yet.

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability or exposed secret.
Use GitHub's private security advisory flow for this repository and include:

- affected command or module;
- reproduction steps;
- expected and observed behavior;
- impact assessment;
- a proposed mitigation, if available.

Do not include live provider credentials in the report.

## Security model

Anka assumes the local developer controls the selected workspace and terminal.
It does not treat model output as trusted.

The following controls are enforced:

- generated paths must remain inside the workspace;
- `.git` and `.anka` cannot be modified by generated patches;
- file batches use atomic replacement and rollback;
- Safe mode requires explicit approval;
- Python and terminal tools are disabled by default;
- credentials are resolved from environment variables, OS keyring, or a
  permission-restricted file outside the repository.

## Known boundaries

- Repository snippets are sent to the configured model provider.
- Conversation history is stored as plaintext JSON under the Anka configuration
  directory.
- The optional REST API has no built-in authentication.
- Autonomous mode and API `auto_apply=true` intentionally bypass interactive
  approval.
- A local shell command, once explicitly authorized, runs with the permissions
  of the Anka process.

Use a dedicated operating-system account, container, or disposable workspace
for untrusted repositories and autonomous execution.

## Secret handling

Never commit:

- `.anka/credentials.json`;
- `.env` files;
- private keys;
- provider tokens;
- session files containing sensitive prompts or responses.

If a credential appears in an archive, terminal recording, commit, or pull
request, revoke and rotate it immediately. Removing it from the latest revision
does not invalidate the exposed value.
