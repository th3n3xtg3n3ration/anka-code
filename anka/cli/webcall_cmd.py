# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka webcall`: set up the services that may start work by a signed call, and listen for them."""

from __future__ import annotations

from pathlib import Path

import typer

from anka.cli import webcall
from anka.cli.language import t

webcall_app = typer.Typer(help="Let other services start work here by a signed web call.")
DEFAULT_PORT = 8790
PROJECT_OPTION = typer.Option(..., "--project", help="The project folder the service works in")


@webcall_app.command("add")
def add_cmd(
    name: str = typer.Argument(..., help="The service's name, such as my-tracker"),
    project: Path = PROJECT_OPTION,
    budget: float = typer.Option(webcall.DEFAULT_BUDGET, "--budget", help="Dollars per call"),
) -> None:
    """Set up a service. Its secret is shown once: give it to that service and keep it there."""
    try:
        secret = webcall.add(name, project.expanduser().resolve(), budget)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(t("Service {name} is set up for {folder}.", name=name, folder=project.resolve()))
    typer.echo(t("Its secret, shown once. Keep it with the service, never in a project:"))
    typer.echo(secret)
    if webcall.where(name) == webcall.KEY_PLACE:
        typer.echo(t("The secret is kept in the system key store, not in a file."))
    else:
        typer.echo(
            t(
                "There is no system key store here, so the secret is kept in a file only you can read, in the settings folder."
            )
        )


@webcall_app.command("list")
def list_cmd() -> None:
    """Show the services. Their secrets are not shown."""
    found = webcall.services()
    if not found:
        typer.echo(t("No web services yet. Add one with: anka webcall add NAME --project PATH"))
        return
    for name, item in sorted(found.items()):
        folder, budget = item.get("project", ""), item.get("budget", "")
        typer.echo(f"{name}  {folder}  {budget}")


@webcall_app.command("remove")
def remove_cmd(name: str = typer.Argument(..., help="The service's name")) -> None:
    """Remove a service: its calls are refused from now on."""
    try:
        webcall.remove(name)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(t("Removed the web service {name}.", name=name))


@webcall_app.command("serve")
def serve_cmd(
    host: str = typer.Option(
        "127.0.0.1", "--host", help="Only this computer, unless you name another"
    ),
    port: int = typer.Option(DEFAULT_PORT, "--port", min=1024, max=65535),
) -> None:
    """Listen for signed calls until you stop it with Ctrl+C. Nothing listens before this."""
    if not webcall.services():
        raise typer.BadParameter(t("Add a service first: anka webcall add NAME --project PATH"))
    server = webcall.make_server(host, port)
    typer.echo(
        t(
            "Listening on {host}:{port} for calls to /call/NAME. Stop with Ctrl+C.",
            host=host,
            port=port,
        )
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
