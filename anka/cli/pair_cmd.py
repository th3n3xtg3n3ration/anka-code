# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka pair`: let an outside program see the questions Anka waits for, and answer some of them.

`anka pair NAME` gives a one-time code for NAME; `anka pair list`, `anka pair remove NAME`, and
`anka pair serve` (the local API on 127.0.0.1 only) are the rest. The rights are in anka/api/pairing.py.
"""

from __future__ import annotations

from typing import Any, List, Optional, Tuple

import typer
from rich.markup import escape
from typer.core import TyperGroup

from anka.api import pairing
from anka.cli.language import t
from anka.cli.ui.style import make_console

SUBCOMMANDS = ("list", "remove", "serve")


class PairGroup(TyperGroup):
    """`anka pair NAME` is the issue command; a word that is no subcommand is a program's name."""

    def resolve_command(self, ctx: Any, args: List[str]) -> Tuple[Optional[str], Any, List[str]]:
        if args and args[0] not in self.commands and args[0] != "--help":
            return "issue", self.commands["issue"], args
        return super().resolve_command(ctx, args)


def build() -> typer.Typer:
    app = typer.Typer(
        cls=PairGroup,
        help=t("Pair an outside program: a one-time code, two rights."),
        no_args_is_help=True,
    )

    @app.command(
        "issue",
        hidden=True,
        help=t("Make a one-time code for a program: good for five minutes, one wrong try."),
    )
    def issue(
        name: str = typer.Argument(..., help=t("The program's name, such as its own name")),
        yes: bool = typer.Option(False, "--yes", "-y", help=t("Do not ask first")),
    ) -> None:
        console = _console()
        try:
            clean = pairing.valid_name(name)
        except pairing.PairError as exc:
            raise typer.BadParameter(str(exc)) from exc
        if not pairing.api_installed():  # Before any code is made.
            raise typer.BadParameter(pairing.needs_api_text())
        if clean in SUBCOMMANDS:
            raise typer.BadParameter(
                t("{name} is a word of this command; choose another name", name=clean)
            )
        console.print(
            escape(
                t(
                    "{name} may see the questions Anka waits for, and answer the ones you could answer yourself with allow once or no.",
                    name=clean,
                )
            )
        )
        console.print(
            escape(
                t(
                    "It may never say always, change settings, see keys, or allow a full access question."
                )
            )
        )
        if not yes and not typer.confirm(t("Make a code for {name}?", name=clean), default=False):
            console.print(f"[dim]{escape(t('Nothing was made.'))}[/dim]")
            return
        try:
            code = pairing.new_code(clean)
        except pairing.PairError as exc:
            raise typer.BadParameter(str(exc)) from exc
        console.print(escape(t("The code for {name}: {code}", name=clean, code=code)))
        console.print(
            escape(
                t(
                    "Good for five minutes, and one wrong try. Enter it in {name}; its token comes back to that program, and Anka never shows it.",
                    name=clean,
                )
            )
        )

    @app.command("list", help=t("The paired programs and the rights each one has."))
    def list_pairs() -> None:
        console = _console()
        found = pairing.listing()
        if not found:
            console.print(f"[dim]{escape(t('No program is paired.'))}[/dim]")
            return
        for item in found:
            console.print(escape(f"{item['name']}: {', '.join(item['rights'])}"))

    @app.command("remove", help=t("Forget a paired program: its token stops working at once."))
    def remove(name: str = typer.Argument(..., help=t("The program's name"))) -> None:
        console = _console()
        try:
            done = pairing.remove(name)
        except pairing.PairError as exc:
            raise typer.BadParameter(str(exc)) from exc
        console.print(
            escape(
                t("Removed {name}.", name=name)
                if done
                else t("No program {name} is paired", name=name)
            )
        )

    @app.command(
        "serve", help=t("Run the local API for paired programs, on 127.0.0.1 only, until Ctrl+C.")
    )
    def serve(port: int = typer.Option(8765, "--port", "-p", help=t("Port on 127.0.0.1"))) -> None:
        if not 1024 <= port <= 65535:
            raise typer.BadParameter(t("Port must be between 1024 and 65535"))
        if not pairing.api_installed():
            raise typer.BadParameter(pairing.needs_api_text())
        console = _console()
        console.print(escape(t("Listening on 127.0.0.1 only. Press Ctrl+C to stop.")))
        import uvicorn  # Imported here: only this command needs the web packages.

        uvicorn.run("anka.api.server:app", host="127.0.0.1", port=port, log_level="warning")

    return app


def _console() -> Any:
    return make_console()
