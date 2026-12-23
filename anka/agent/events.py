"""What the agent tells its surroundings, and what it asks them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence


@dataclass
class FileChange:
    """New content for one file; None stands for "does not exist"."""

    path: str
    before: Optional[bytes]
    after: Optional[bytes]

    @staticmethod
    def _text(data: Optional[bytes]) -> str:
        return (data or b"").decode("utf-8", errors="replace")

    # The names the diff renderer expects.
    @property
    def original(self) -> str:
        return self._text(self.before)

    @property
    def content(self) -> str:
        return self._text(self.after)

    @property
    def verb(self) -> str:
        if self.before is None:
            return "Create"
        return "Delete" if self.after is None else "Edit"


@dataclass
class Approval:
    """Something the user has to allow first."""

    kind: str  # "edit", "command", or "fetch"
    title: str
    detail: str = ""
    change: Optional[FileChange] = None
    # What "always" would allow from now on; empty when it cannot be remembered.
    rule: str = ""


@dataclass
class Decision:
    """The user's answer."""

    allowed: bool
    always: bool = False


class AgentEvents:
    """Hooks for a user interface. Without one nothing gets approved."""

    def stream(self, kind: str, fragment: str) -> None:
        """Model output as it arrives; see ``GatewayRequest.on_stream``."""

    def message(self, text: str) -> None:
        """A finished piece of text for the user."""

    def tool_started(self, name: str, args: Dict[str, Any]) -> None:
        """A tool begins to run."""

    def tool_output(self, fragment: str) -> None:
        """Live output of the running command."""

    def tool_finished(self, name: str, args: Dict[str, Any], outcome: Any) -> None:
        """A tool returned its ``ToolOutcome``."""

    def plan(self, steps: Sequence[Dict[str, str]]) -> None:
        """The agent's task list changed; each step has "step" and "status"."""

    def working(self, label: str) -> None:
        """What happens now, when it is neither the model nor a tool."""

    def notice(self, text: str) -> None:
        """Something the user should know."""

    def tests(self, report: Any, attempt: int) -> None:
        """The project's tests ran against the change."""

    async def approve(self, request: Approval) -> Decision:
        """Ask for permission."""
        return Decision(allowed=False)

    async def ask(self, question: str, options: Sequence[str]) -> Optional[str]:
        """Put the agent's question to the user; None means no answer."""
        return None

    def take_messages(self) -> List[str]:
        """Return what the user typed while the agent was working."""
        return []
