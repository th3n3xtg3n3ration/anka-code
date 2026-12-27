# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka log: what Anka recorded about its runs, with no requests, answers or keys in it."""

import logging
import os
import stat

import pytest
from typer.testing import CliRunner

from anka.cli import log_cmd
from anka.cli.main import app


@pytest.fixture(autouse=True)
def no_handler_left_behind():
    yield
    log_cmd.uninstall()
    logging.getLogger(log_cmd.LOGGER).setLevel(logging.NOTSET)


def test_nothing_is_recorded_before_a_run_and_the_file_is_not_made(tmp_path):
    assert log_cmd.lines() == []
    assert not log_cmd.path().exists()


def test_a_run_records_its_start_and_its_end_with_the_code(tmp_path):
    with log_cmd.run():
        pass
    found = log_cmd.lines()
    assert any("start anka" in line for line in found)
    assert any(line.endswith("end with code 0") for line in found)


def test_an_exit_code_and_a_crash_are_recorded_as_errors(tmp_path):
    with pytest.raises(SystemExit):
        with log_cmd.run():
            raise SystemExit(3)
    with pytest.raises(KeyError):
        with log_cmd.run():
            raise KeyError("secret-looking request text")
    errors = log_cmd.lines(errors=True)
    assert any("end with code 3" in line for line in errors)
    assert any("stopped by KeyError" in line for line in errors)
    assert not any("secret-looking" in line for line in log_cmd.lines())


def test_warnings_keep_the_message_but_not_keys_or_traceback(tmp_path):
    log_cmd.install()
    logger = logging.getLogger("anka.models.adapters.example")
    logger.warning("provider refused: api_key=sk-ant-api03-ABCDEFGHIJKLMNOP")
    try:
        raise ValueError("line with the words of the request: write my diary")
    except ValueError:
        logger.exception("failed after a request")
    text = log_cmd.path().read_text(encoding="utf-8")
    assert "provider refused" in text
    assert "sk-ant-api03" not in text
    assert "write my diary" not in text
    assert "Traceback" not in text


def test_info_of_anka_loggers_is_not_recorded_but_warnings_are(tmp_path):
    log_cmd.install()
    logging.getLogger("anka.cli.shell").info("the user typed a request")
    logging.getLogger("anka.cli.shell").warning("a model answer came back late")
    text = log_cmd.path().read_text(encoding="utf-8")
    assert "typed a request" not in text
    assert "came back late" in text


def test_a_long_message_is_cut(tmp_path):
    log_cmd.install()
    logging.getLogger("anka.x").warning("a" * 5000)
    line = [line for line in log_cmd.lines() if "anka.x" not in line or "aaaa" in line][-1]
    assert len(line) < log_cmd.LINE_MAX + 60


@pytest.mark.skipif(os.name == "nt", reason="file modes are not kept on Windows")
def test_the_file_is_private(tmp_path):
    log_cmd.install()
    assert stat.S_IMODE(log_cmd.path().stat().st_mode) == 0o600


def test_the_file_rolls_over_at_one_megabyte(tmp_path, monkeypatch):
    monkeypatch.setattr(log_cmd, "MAX_BYTES", 2_000)
    log_cmd.install()
    logger = logging.getLogger("anka.x")
    for index in range(200):
        logger.warning("entry %d %s", index, "x" * 50)
    assert log_cmd.path().with_name("anka.log.1").is_file()
    assert log_cmd.path().stat().st_size < 2_000 + 400
    assert len(log_cmd.lines(count=1000)) > 10


def test_the_command_shows_the_last_lines_and_the_errors(tmp_path):
    with pytest.raises(SystemExit):
        with log_cmd.run():
            raise SystemExit(2)
    runner = CliRunner()
    result = runner.invoke(app, ["log", "--errors"])
    assert result.exit_code == 0
    assert "end with code 2" in result.output
    plain = runner.invoke(app, ["log", "--lines", "1"])
    assert plain.exit_code == 0
    assert len(plain.output.strip().splitlines()) == 1


def test_the_command_says_when_nothing_is_recorded(tmp_path):
    result = CliRunner().invoke(app, ["log"])
    assert result.exit_code == 0
    assert "nothing yet" in result.output


def _settings(tmp_path, text):
    log_cmd.path().parent.mkdir(parents=True, exist_ok=True)
    (log_cmd.path().parent / "anka.yaml").write_text(text, encoding="utf-8")


def test_the_default_detail_is_warnings_and_info_is_not_written(tmp_path):
    log_cmd.install()
    logging.getLogger("anka.x").info("routine step")
    logging.getLogger("anka.x").warning("a warning")
    text = log_cmd.path().read_text(encoding="utf-8")
    assert "routine step" not in text
    assert "a warning" in text


def test_info_detail_writes_routine_steps_of_anka_too(tmp_path):
    _settings(tmp_path, "log_detail: info\n")
    log_cmd.install()
    logging.getLogger("anka.x").info("routine step")
    assert "routine step" in log_cmd.path().read_text(encoding="utf-8")


def test_errors_detail_leaves_out_warnings(tmp_path):
    _settings(tmp_path, "log_detail: errors\n")
    log_cmd.install()
    logging.getLogger("anka.x").warning("a warning")
    logging.getLogger("anka.x").error("an error")
    text = log_cmd.path().read_text(encoding="utf-8")
    assert "a warning" not in text
    assert "an error" in text


@pytest.mark.parametrize(
    "text", ["log_detail: loud\n", "log_detail: [1]\n", "[unclosed\n", "- a list\n"]
)
def test_a_wrong_or_broken_setting_keeps_the_default(tmp_path, text):
    _settings(tmp_path, text)
    assert log_cmd.detail() == logging.WARNING


def test_the_setting_is_read_from_the_anka_folder_only(tmp_path):
    assert log_cmd.detail() == logging.WARNING
    _settings(tmp_path, "log_detail: info\n")
    assert log_cmd.detail() == logging.INFO
