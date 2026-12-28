# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Making and editing a picture from the console: the price is shown, one yes, a new file."""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any, Optional

from rich.console import Console
from rich.text import Text

from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable
from anka.models import images as provider_images
from anka.models.images import ImageAdapter, ImageError

FOLDER = "images"
EDITABLE = (".png", ".jpg", ".jpeg", ".webp")
MAX_NAMES = 9_999


def slug(prompt: str) -> str:
    """The first three words of the prompt, as a file name part; "picture" when none is plain."""
    words = re.findall(r"[a-z0-9]+", prompt.lower())[:3]
    return "-".join(words)[:40] or "picture"


def extension(data: bytes) -> str:
    """The file ending that the picture's own first bytes say; the provider's answer is trusted for
    nothing else."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"RIFF"):
        return ".webp"
    return ".png"


def save_new(root: Path, prompt: str, data: bytes) -> str:
    """Save the picture as a new file in images/; an existing file is never replaced.

    The file is made exclusively, so two saves never take the same name; if the write fails the
    half-made file is removed again.
    """
    folder = root / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    base = slug(prompt)
    for number in range(1, MAX_NAMES):
        path = folder / f"{base}-{number}{extension(data)}"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
        except BaseException:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            raise
        return path.relative_to(root).as_posix()
    raise ImageError(t("No free file name in {folder}", folder=FOLDER))


# Words that say the price is not known; they are kept too, so the question is not asked again.
UNKNOWN_PRICE = frozenset(
    {"", "i do not know", "idk", "unknown", "bilmiyorum", "bilmiyom", "bilmem"}
)


def parse_price(said: str) -> Optional[float]:
    """The price of one picture in dollars that the user typed, or None when it is not known."""
    words = " ".join(said.strip().lower().split())
    if words in UNKNOWN_PRICE:
        return None
    number = re.sub(r"\s*(\$|usd|dolar|dollars?)\s*$", "", words).replace(",", ".")
    try:
        value = float(number)
    except ValueError:
        return None
    return value if 0 <= value < 1_000_000 else None


def price_line(price: float) -> str:
    if price > 0:
        return t("About ${price} for this picture, by the price you set", price=f"{price:.2f}")
    return t("The price is not known here, so it is not shown. Every picture still asks first.")


async def make_picture(
    screen: Any,
    console: Console,
    config: Any,
    api_key: str,
    root: Path,
    prompt: str,
    source: Optional[bytes] = None,
    *,
    adapter: Optional[ImageAdapter] = None,
) -> Optional[str]:
    """Make one picture after a yes; it is saved as a new file, and its name is returned."""
    if adapter is None:
        if not config.provider:
            raise RuntimeError(
                t("No picture provider is chosen. Set images.provider in the settings")
            )
        try:
            adapter = provider_images.adapter_for(
                config.provider, config.base_url, config.model, api_key
            )
        except ImageError as exc:
            raise RuntimeError(str(exc)) from exc
    what = t("Edit a picture") if source is not None else t("Make a picture")
    console.print(Text(printable(f"{what}: {prompt[:120]}"), LOOK.muted))
    console.print(Text(price_line(config.price_usd), LOOK.muted))
    choice = await screen.choose_async(
        t("Make this picture with {provider}?", provider=config.provider),
        [
            Option("yes", t("Yes, make it"), key="y"),
            Option("", t("No, leave it"), key="n"),
        ],
    )
    if not choice:
        console.print(Text(t("Nothing was made."), LOOK.muted))
        return None
    try:
        if source is None:
            data = await asyncio.to_thread(adapter.generate, prompt)
        else:
            data = await asyncio.to_thread(adapter.edit, source, prompt)
    except ImageError as exc:
        raise RuntimeError(str(exc)) from exc
    name = save_new(root, prompt, data)
    console.print(Text.assemble(("✓ ", LOOK.good), printable(name)))
    return name
