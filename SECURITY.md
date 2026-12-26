# Security policy

## Supported versions

Anka Code is an alpha. Security fixes go into the latest version only.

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
- `.git`, `.anka`, and `.anka.yaml` cannot be modified by generated patches, at any
  depth and in any letter case;
- commands and generated code run in a sandbox that denies network access, writes outside
  a temporary copy, and common credential locations, and inherits no provider keys. On Windows
  only the tests of Python projects run that way, in an AppContainer that cannot read your user
  folder at all ([what it keeps in](docs/limits.md#the-sandbox-on-windows)); commands always ask;
- with access `net` (macOS only), a command reaches the network only through a proxy that
  Anka starts for that run on a random loopback port, with a password made for that run.
  The proxy takes only port 443 of the hosts in `sandbox.allowed_hosts` from your global
  settings, resolves each name itself, refuses any address that is not public, and connects
  to the address it checked. Linux and Windows refuse `net`. Unattended runs get it only
  with `sandbox: unattended: true` in the global settings. Rules without a word never grant
  it, only `net:` or `full:` rules do;
- a command that needs more than the sandbox is shown to you first, in the console;
- without a working sandbox, changes are not tested and every command is asked about, or
  refused when nobody is there;
- `anka run` and unattended tasks work on a copy that lacks the files Git ignores, and
  cannot get anything approved that leaves the sandbox;
- unattended tasks are applied only after the project's tests pass;
- MCP servers and own model servers come from your global settings, never from a project;
- file batches use atomic replacement and rollback;
- the console and `anka run` ask before changing files, unless you switch that off;
- credentials are resolved from environment variables, OS keyring, or a
  permission-restricted file outside the repository.

## Known boundaries

- Repository snippets are sent to the configured model provider.
- An allowed host is also a way out for data. A command with access `net` can send anything
  it likes to a host in `sandbox.allowed_hosts`, such as a package registry, including your
  code and anything else the command can read. Only list hosts you trust with that.
- Conversation history is stored as plaintext JSON under the Anka configuration
  directory.
- The optional REST API has one bearer token and no per-user authorization.
- The sandbox hides common credential locations, not every private file: code under
  test can read other files of your account, though it cannot send them anywhere.
  Its output is sent to the model provider when a repair is attempted.
- The task queue, restore points, and console history are stored unencrypted under
  the Anka configuration directory, readable only by your account.
- Editing without asking, `--approval-mode Autonomous`, `anka work`, and API `auto_apply=true` intentionally bypass
  interactive approval.
- A search query goes to the search service. Anka shows it to you until you allow
  searching for the project.
- Pictures you attach are sent to the model provider.
- Programs that keep running, such as a development server, are outside the sandbox.
  Anka shows each command before it starts.
- `anka issue` takes its task from an issue, which on a public repository anybody can write.
  The work stays in the sandbox, comments of strangers and changes to workflows are left out,
  and the result is a pull request that a person has to review.
- Build results of Go, Rust, Gradle and Swift are kept between runs in `~/.cache/anka`, where sandboxed code
  can write. They are used for nothing but later sandboxed runs of the same project.
- MCP servers run outside the sandbox with your permissions, without the keys of model
  providers. What their tools return is sent to the model.
- A command you allow outside the sandbox, or start with `!`, runs with your own
  permissions.

Use a dedicated operating-system account, container, or disposable workspace
for untrusted repositories and autonomous execution.

## Secret handling

Never commit:

- `~/.anka/credentials.json` (in your home folder, not in a project);
- `.env` files;
- private keys;
- provider tokens;
- session files containing sensitive prompts or responses.

If a credential appears in an archive, terminal recording, commit, or pull
request, revoke and rotate it immediately. Removing it from the latest revision
does not invalidate the exposed value.
