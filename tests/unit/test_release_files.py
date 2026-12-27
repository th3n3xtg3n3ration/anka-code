# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The package recipes (Homebrew, WinGet) are valid in form and match their version."""

import hashlib
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import packages  # noqa: E402

SHA = re.compile(r"^[0-9a-f]{64}$")
URL = "https://example.org/anka_code-0.40.0.tar.gz"
ZIP = "https://example.org/anka-code-0.40.0-windows.zip"


def test_homebrew_formula_has_address_hash_and_version(tmp_path):
    written = packages.write_all(tmp_path, "0.40.0", URL, "a" * 64)
    formula = (tmp_path / "homebrew" / "anka-code.rb").read_text(encoding="utf-8")
    assert written == [tmp_path / "homebrew" / "anka-code.rb"]
    assert f'url "{URL}"' in formula
    assert re.search(r'sha256 "([0-9a-f]{64})"', formula).group(1) == "a" * 64
    assert 'assert_match "0.40.0"' in formula
    assert formula.count("\nend\n") == 1 and formula.startswith("class AnkaCode < Formula")


def test_winget_manifests_match_the_version(tmp_path):
    packages.write_all(tmp_path, "0.40.0", URL, "a" * 64, ZIP, "b" * 64)
    folder = tmp_path / "winget" / "A" / "AnkaCode.AnkaCode" / "0.40.0"
    names = sorted(path.name for path in folder.iterdir())
    assert names == [
        "AnkaCode.AnkaCode.installer.yaml",
        "AnkaCode.AnkaCode.locale.en-US.yaml",
        "AnkaCode.AnkaCode.yaml",
    ]
    docs = {
        p.name: list(yaml.safe_load_all(p.read_text(encoding="utf-8"))) for p in folder.iterdir()
    }
    for name, parts in docs.items():
        assert len(parts) == 1, name
        doc = parts[0]
        assert doc["PackageIdentifier"] == "AnkaCode.AnkaCode", name
        assert doc["PackageVersion"] == "0.40.0", name
        assert doc["ManifestVersion"] == "1.6.0", name
    installer = docs["AnkaCode.AnkaCode.installer.yaml"][0]["Installers"][0]
    assert installer["InstallerUrl"] == ZIP and SHA.match(installer["InstallerSha256"])
    assert installer["NestedInstallerFiles"][0]["RelativeFilePath"] == "anka.exe"
    kinds = sorted(doc["ManifestType"] for doc in (p[0] for p in docs.values()))
    assert kinds == ["defaultLocale", "installer", "version"]


def test_no_winget_files_without_a_windows_zip(tmp_path):
    written = packages.write_all(tmp_path, "0.40.0", URL, "a" * 64)
    assert len(written) == 1 and not (tmp_path / "winget").exists()


@pytest.mark.parametrize(
    "bad", ["http://x.org/a.tgz", "https://x.org/a b.tgz", "file:///etc/x", "x"]
)
def test_addresses_must_be_one_https_link(bad):
    with pytest.raises(ValueError):
        packages.checked_url(bad)


@pytest.mark.parametrize("bad", ["abc", "g" * 64, "a" * 63])
def test_hash_must_be_sha256_hex(bad):
    with pytest.raises(ValueError):
        packages.checked_sha(bad)


@pytest.mark.parametrize("bad", ["0.40", "v0.40.0", "0.40.0-rc1"])
def test_version_must_be_plain(tmp_path, bad):
    with pytest.raises(ValueError):
        packages.write_all(tmp_path, bad, URL, "a" * 64)


def test_hash_of_a_local_file_is_computed(tmp_path):
    archive = tmp_path / "archive.tar.gz"
    archive.write_bytes(b"anka")
    assert packages.sha256_of(archive) == hashlib.sha256(b"anka").hexdigest()
