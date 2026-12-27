# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The container image, read as text: no key in it, no root, and a pinned base. No image is built here."""

import fnmatch
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
IGNORE = [
    line.strip()
    for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.startswith("#")
]
SECRET_WORD = re.compile(r"(?i)key|token|secret|password|credential")


def _instructions():
    joined = re.sub(r"\\\n\s*", " ", DOCKERFILE)
    return [
        line.strip() for line in joined.splitlines() if line.strip() and not line.startswith("#")
    ]


def test_the_base_image_is_a_pinned_python_not_latest():
    froms = [line for line in _instructions() if line.upper().startswith("FROM ")]
    assert len(froms) == 1
    assert re.fullmatch(r"FROM python:3\.\d+-slim", froms[0])


def test_the_image_runs_as_a_user_that_is_not_root_and_nothing_runs_after_it():
    lines = _instructions()
    users = [index for index, line in enumerate(lines) if line.upper().startswith("USER ")]
    assert users and lines[users[-1]].split()[1] != "root"
    assert not [line for line in lines[users[-1] + 1 :] if line.upper().startswith("RUN")]


def test_the_entrypoint_is_anka_and_the_project_is_the_work_folder():
    assert 'ENTRYPOINT ["anka"]' in _instructions()
    assert "WORKDIR /work" in _instructions()


def test_no_key_or_secret_word_is_set_or_passed_in_the_image():
    for line in _instructions():
        if line.upper().startswith(("ENV", "ARG")):
            assert not SECRET_WORD.search(line), line


def test_the_settings_folder_is_a_volume_not_a_copy_of_the_host():
    assert 'VOLUME ["/home/anka/.anka"]' in _instructions()
    assert "ANKA_CONFIG_DIR=/home/anka/.anka" in DOCKERFILE


@pytest.mark.parametrize(
    "name",
    [".env", ".env.local", "id_rsa.key", "cert.pem", "credentials.json", "secrets.txt", ".anka"],
)
def test_files_that_look_like_keys_are_left_out_of_the_build(name):
    assert any(fnmatch.fnmatch(name, pattern) for pattern in IGNORE), name


def test_no_file_in_the_repository_looks_like_a_key_or_an_env_file():
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout.split()
    suspicious = [
        name
        for name in tracked
        if name.endswith((".key", ".pem", ".p12", ".pfx")) or Path(name).name in (".env",)
    ]
    assert suspicious == []


def test_the_build_context_drops_the_history_and_the_tests():
    for name in (".git", "tests", ".env"):
        assert name in IGNORE
