# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Write the Homebrew formula and the WinGet manifests of one release: python tools/packages.py

Nothing is published here. The script takes the address of a file that is already published (the
PyPI source archive for Homebrew, the zip for WinGet) and its sha256, either given or computed from
a local copy of the same file. The owner's accounts are needed to hand the files in; see
docs/packaging.md.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SHA = re.compile(r"^[0-9a-f]{64}$")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
WINGET_ID = "AnkaCode.AnkaCode"
PUBLISHER = "Anka Code Authors"
HOMEPAGE = "https://github.com/th3n3xtg3n3ration/anka-code"
LICENSE = "MIT"
SUMMARY = "A coding agent for the terminal. Writes code. Runs the tests. Fixes what broke."


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def checked_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.netloc or any(c.isspace() for c in url):
        raise ValueError(f"The address must be one https link without spaces: {url}")
    return url


def checked_sha(value: str) -> str:
    value = value.strip().lower()
    if not SHA.match(value):
        raise ValueError("The sha256 must be 64 hexadecimal characters")
    return value


def homebrew_formula(version: str, url: str, sha: str) -> str:
    """A source formula. Its Python resources are added with `brew update-python-resources`."""
    return "\n".join(
        [
            "class AnkaCode < Formula",
            "  include Language::Python::Virtualenv",
            "",
            f'  desc "{SUMMARY}"',
            f'  homepage "{HOMEPAGE}"',
            f'  url "{url}"',
            f'  sha256 "{sha}"',
            f'  license "{LICENSE}"',
            "",
            '  depends_on "python@3.12"',
            "",
            "  def install",
            "    virtualenv_install_with_resources",
            "  end",
            "",
            "  test do",
            f'    assert_match "{version}", shell_output("#{{bin}}/anka --version")',
            "  end",
            "end",
            "",
        ]
    )


def winget_manifests(version: str, url: str, sha: str) -> Dict[str, str]:
    """Three files of the WinGet 1.6.0 schema: version, installer and the English locale."""
    head = f"PackageIdentifier: {WINGET_ID}\nPackageVersion: {version}\n"
    tail = "ManifestType: {kind}\nManifestVersion: 1.6.0\n"
    return {
        f"{WINGET_ID}.yaml": (head + "DefaultLocale: en-US\n" + tail.format(kind="version")),
        f"{WINGET_ID}.installer.yaml": (
            head
            + "InstallerType: zip\n"
            + "Installers:\n"
            + "  - Architecture: x64\n"
            + f"    InstallerUrl: {url}\n"
            + f"    InstallerSha256: {sha}\n"
            + "    NestedInstallerType: portable\n"
            + "    NestedInstallerFiles:\n"
            + "      - RelativeFilePath: anka.exe\n"
            + "        PortableCommandAlias: anka\n"
            + tail.format(kind="installer")
        ),
        f"{WINGET_ID}.locale.en-US.yaml": (
            head
            + "PackageLocale: en-US\n"
            + f"Publisher: {PUBLISHER}\n"
            + "PackageName: Anka Code\n"
            + f"License: {LICENSE}\n"
            + f"ShortDescription: {SUMMARY}\n"
            + f"PackageUrl: {HOMEPAGE}\n"
            + tail.format(kind="defaultLocale")
        ),
    }


def write_all(
    out: Path,
    version: str,
    source_url: str,
    source_sha: str,
    windows_url: Optional[str] = None,
    windows_sha: Optional[str] = None,
) -> List[Path]:
    if not VERSION.match(version):
        raise ValueError("The version must look like 0.40.0")
    written: List[Path] = []
    formula = out / "homebrew" / "anka-code.rb"
    formula.parent.mkdir(parents=True, exist_ok=True)
    formula.write_text(homebrew_formula(version, source_url, source_sha), encoding="utf-8")
    written.append(formula)
    if windows_url and windows_sha:
        folder = out / "winget" / WINGET_ID[0].upper() / WINGET_ID / version
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in winget_manifests(version, windows_url, windows_sha).items():
            path = folder / name
            path.write_text(text, encoding="utf-8")
            written.append(path)
    return written


def main(argv: Optional[List[str]] = None) -> int:
    from anka import __version__

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", default=__version__, help="release version, such as 0.40.0")
    parser.add_argument("--url", required=True, help="published address of the source archive")
    parser.add_argument("--sha256", help="its sha256, if known")
    parser.add_argument("--file", type=Path, help="a local copy of the same archive, to hash")
    parser.add_argument("--windows-url", help="published address of the Windows zip")
    parser.add_argument("--windows-sha256", help="its sha256, if known")
    parser.add_argument("--windows-file", type=Path, help="a local copy of the zip, to hash")
    parser.add_argument("--out", type=Path, default=ROOT / "packaging", help="where to write")
    args = parser.parse_args(argv)
    try:
        sha = _pick(args.sha256, args.file, "source archive")
        win_sha = (
            _pick(args.windows_sha256, args.windows_file, "Windows zip")
            if (args.windows_url or args.windows_sha256 or args.windows_file)
            else None
        )
        written = write_all(
            args.out,
            args.version,
            checked_url(args.url),
            sha,
            checked_url(args.windows_url) if args.windows_url else None,
            win_sha,
        )
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for path in written:
        print(path)
    return 0


def _pick(given: Optional[str], file: Optional[Path], what: str) -> str:
    if given:
        return checked_sha(given)
    if file is not None:
        return sha256_of(file)
    raise ValueError(f"Give the sha256 of the {what}, or a local copy of it with --file")


if __name__ == "__main__":
    raise SystemExit(main())
