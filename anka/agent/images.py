"""Pictures that belong to a request: finding, reading, and pasting them."""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Providers accept 5 MB of base64, which grows by a third.
MAX_IMAGE_BYTES = 3_500_000
MAX_IMAGES = 10
SHRUNK_PIXELS = 1_800
ENDING = r"\.(?:png|jpe?g|gif|webp)"
# A name in quotes, or one whose spaces are escaped, as terminals write dropped
# files. Only plain spaces separate words: macOS puts others into file names.
MENTION = re.compile(
    rf"""(?:^|(?<=[\s(]))(?:
        @?'(?P<single>[^'\n]+{ENDING})' |
        @?"(?P<double>[^"\n]+{ENDING})" |
        (?P<plain>(?:@|~/|/)(?:\\.|[^\\ \t\n'"])*?{ENDING})(?!\w)
    )""",
    re.IGNORECASE | re.VERBOSE,
)
SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF8", "image/gif"),
)
READ_CLIPBOARD = """\
set imageData to the clipboard as «class PNGf»
set target to open for access POSIX file (system attribute "ANKA_IMAGE") with write permission
write imageData to target
close access target"""


def media_type(data: bytes) -> str:
    """Name the format by content; a wrong file name would be an error at the provider."""
    for signature, name in SIGNATURES:
        if data.startswith(signature):
            return name
    return "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else ""


def load_image(path: Path) -> Dict[str, str]:
    """Read one picture into the form messages carry."""
    size = path.stat().st_size
    data = path.read_bytes() if size <= MAX_IMAGE_BYTES else _shrunk(path)
    kind = media_type(data)
    if not kind:
        raise RuntimeError(f"{path.name} is not a PNG, JPEG, GIF, or WebP image")
    return {
        "name": path.name,
        "media_type": kind,
        "data": base64.b64encode(data).decode("ascii"),
    }


def _shrunk(path: Path) -> bytes:
    if shutil.which("sips"):
        with tempfile.TemporaryDirectory(prefix="anka-image-") as folder:
            target = Path(folder) / "small.jpg"
            subprocess.run(
                ["sips", "-s", "format", "jpeg", "-Z", str(SHRUNK_PIXELS)]
                + [str(path), "--out", str(target)],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if target.is_file() and target.stat().st_size <= MAX_IMAGE_BYTES:
                return target.read_bytes()
    raise RuntimeError(f"{path.name} is larger than 3.5 MB; make it smaller first")


def find_images(text: str, root_path: Path) -> Tuple[List[Dict[str, str]], List[str]]:
    """Load the pictures a text mentions; return them and what went wrong."""
    images: List[Dict[str, str]] = []
    problems: List[str] = []
    seen = set()
    for match in MENTION.finditer(text):
        plain = match["plain"]
        name = re.sub(r"\\(.)", r"\1", plain) if plain else match["single"] or match["double"]
        path = root_path / Path(name[1:] if name.startswith("@") else name).expanduser()
        if path in seen or not path.is_file():
            continue  # Perhaps a file that is still to be made.
        seen.add(path)
        if len(images) == MAX_IMAGES:
            problems.append(f"Only the first {MAX_IMAGES} images were attached")
            break
        try:
            images.append(load_image(path))
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            problems.append(str(exc))
    return images, problems


def clipboard_image() -> Optional[Path]:
    """Save the picture in the clipboard to a private file, if there is one."""
    handle, name = tempfile.mkstemp(prefix="anka-image-", suffix=".png")
    os.close(handle)
    path = Path(name)
    try:
        if sys.platform == "darwin":
            subprocess.run(
                ["osascript", "-e", READ_CLIPBOARD],
                env={**os.environ, "ANKA_IMAGE": name},
                capture_output=True,
                timeout=10,
                check=False,
            )
        else:
            for command in (
                ["wl-paste", "--type", "image/png"],
                ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"],
            ):
                if shutil.which(command[0]):
                    result = subprocess.run(command, capture_output=True, timeout=10, check=False)
                    path.write_bytes(result.stdout)
                    break
        if media_type(path.read_bytes()[:16]):
            return path
    except (OSError, subprocess.SubprocessError):
        pass
    path.unlink(missing_ok=True)
    return None


def image_names(images: Sequence[Dict[str, Any]]) -> str:
    return ", ".join(str(image["name"]) for image in images)
