# Known limits

What Anka Code cannot do yet, or where you should be careful. Version 0.2.

| Area | Limit |
| --- | --- |
| Tests | A change is as good as the project's tests. Behavior no test covers is not checked, and Anka does not report coverage. |
| Models | Results depend on the model. Free models can be slow, busy, or wrong; the test run catches only some of it. |
| Linux | The sandbox needs bubblewrap. Ubuntu 24.04 blocks it by default (`kernel.apparmor_restrict_unprivileged_userns`); `anka doctor` shows whether it works. |
| Windows | Not supported. |
| `anka run`, `anka work`, API | They work on a copy without the Git history, the network, or files Git ignores, and cannot install anything. Tasks that need one of these belong in the console. |
| API | One token and one workspace. Not meant for several users or a public address. |
| Extensions | MCP servers cannot be connected. |

Security boundaries are described in [SECURITY.md](../SECURITY.md).
