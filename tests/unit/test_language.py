"""The console's two languages."""

import ast
import re
from pathlib import Path

import pytest

import anka
from anka.cli import language
from anka.cli.commands import COMMAND_LIST
from anka.cli.ui.agent_view import BUSY_LABELS, EDITING
from anka.cli.ui.composer import HINTS, MODES
from anka.cli.ui.palette import MASCOTS, PALETTES
from anka.screen.texts import TEXTS as SCREEN_TEXTS

FIELD = re.compile(r"\{(\w+)\}")


def shown_texts():
    """Every text the source passes to ``t`` or ``counted``."""
    package = Path(anka.__file__).parent
    for path in [*(package / "cli").rglob("*.py"), package / "pull_comments.py"]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if node.func.id not in {"t", "counted"}:
                continue
            for argument in node.args:
                for part in ast.walk(argument):
                    if isinstance(part, ast.IfExp):
                        yield from (
                            side.value
                            for side in (part.body, part.orelse)
                            if isinstance(side, ast.Constant)
                        )
                if isinstance(argument, ast.Constant):
                    yield argument.value


def test_every_text_is_translated():
    texts = {text for text in shown_texts() if text}
    assert len(texts) > 80  # The search above still finds them.
    texts |= {item.description for item in COMMAND_LIST} | {item.group for item in COMMAND_LIST}
    texts |= {meaning for _key, meaning in HINTS} | set(MODES.values()) | set(MASCOTS.values())
    texts |= {palette.description for palette in PALETTES.values()}
    texts |= {*EDITING.values(), *BUSY_LABELS.values()}
    texts |= set(SCREEN_TEXTS.values())
    texts |= {f"{verb} {{subject}}" for verb in EDITING.values()}
    assert texts - set(language.TURKISH) == set()


@pytest.mark.parametrize("english", list(language.TURKISH))
def test_translations_keep_their_values(english):
    turkish = language.TURKISH[english]
    assert sorted(FIELD.findall(turkish)) == sorted(FIELD.findall(english))


def test_the_language_is_found_and_remembered(monkeypatch):
    monkeypatch.delenv("ANKA_LANG")
    monkeypatch.setattr(language.sys, "platform", "linux")
    for name in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    for value, code in (("tr_TR.UTF-8", "tr"), ("de_DE.UTF-8", "en"), ("", "en")):
        monkeypatch.setenv("LANG", value)
        language.load()
        assert language.current() == code
    language.save("tr")
    language.load()
    assert language.t("exit code {code}", code=3) == "çıkış kodu 3"
    assert language.t("not a known text") == "not a known text"
    with pytest.raises(ValueError, match="en, tr"):
        language.use("xx")
