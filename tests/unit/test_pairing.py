# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Outside programs paired with a one-time code: their name, their two rights, what they may see and answer."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from anka.api import pairing
from anka.cli import language
from anka.execution import away_answers
from anka.execution.parking import fingerprint
from anka.kernel.store import WAITING, TaskStore


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch):
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    monkeypatch.setattr(away_answers, "layers_for_run", lambda: ([], []))
    monkeypatch.setattr(pairing, "NOTICES", [])
    yield folder
    language.use("en")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "plan.md").write_text("old\n", encoding="utf-8")
    return folder


def edit(path: str = "plan.md") -> dict:
    return {
        "kind": "edit",
        "path": path,
        "preview": "new\n",
        "text": f"{path} changed",
        "changed": "+new\n-old",
        "changed_count": 2,
    }


def command(text: str = "pytest -q", access: str = "write") -> dict:
    return {"kind": "command", "text": text, "folder": "", "access": access}


def wait_for(project: Path, question: dict) -> str:
    store = TaskStore()
    record = store.submit(project, "change the plan", 5.0)
    assert store.claim_task(record.id, "owner-test") is not None
    assert store.park_for_you(record.id, "owner-test", question)
    assert store.get(record.id).status == WAITING
    return record.id


def paired(name: str = "Helper", now: float = 1_000.0) -> dict:
    """Pairs a program with a fresh code, and returns its pair as the API would see it."""
    code = pairing.new_code(name, now=now)
    token = pairing.claim(name, code, now=now + 1)
    pair = pairing.find(token)
    assert pair is not None
    return pair


# The code ------------------------------------------------------------------


def test_a_code_is_good_for_five_minutes_and_for_one_claim(home):
    code = pairing.new_code("Helper", now=1_000.0)
    token = pairing.claim("Helper", code, now=1_010.0)
    assert len(token) >= 40
    with pytest.raises(pairing.PairError):
        pairing.claim("Helper", code, now=1_020.0)  # The code is used up.


def test_an_old_code_is_refused(home):
    code = pairing.new_code("Helper", now=1_000.0)
    with pytest.raises(pairing.PairError, match="five minutes"):
        pairing.claim("Helper", code, now=1_000.0 + pairing.CODE_SECONDS)


def test_one_wrong_try_uses_the_code_up(home):
    code = pairing.new_code("Helper", now=1_000.0)
    wrong = "AAAA-AAAA" if code.replace("-", "") != "AAAAAAAA" else "BBBB-BBBB"
    with pytest.raises(pairing.PairError, match="wrong"):
        pairing.claim("Helper", wrong, now=1_001.0)
    with pytest.raises(pairing.PairError):
        pairing.claim("Helper", code, now=1_002.0)  # Even the right code is gone now.


def test_the_code_is_typed_without_dashes_or_case(home):
    code = pairing.new_code("Helper", now=1_000.0)
    token = pairing.claim("Helper", code.replace("-", "").lower(), now=1_001.0)
    assert pairing.find(token)["name"] == "Helper"


def test_the_code_alphabet_leaves_out_look_alike_letters(home):
    for _ in range(20):
        code = pairing.new_code("Helper", now=1_000.0).replace("-", "")
        assert not set(code) & set("IL0O1")


def test_a_name_is_plain_and_short(home):
    for bad in ("", "x" * 41, "../etc", "a/b", "name;rm"):
        with pytest.raises(pairing.PairError):
            pairing.new_code(bad)


# The token -----------------------------------------------------------------


def test_the_token_has_its_name_and_exactly_the_two_rights(home):
    pair = paired("Helper")
    assert pair["name"] == "Helper"
    assert pair["rights"] == ["see questions", "answer questions"]


def test_the_token_is_kept_only_as_a_hash(home):
    code = pairing.new_code("Helper", now=1_000.0)
    token = pairing.claim("Helper", code, now=1_001.0)
    kept = (home / "pairs" / "pairs.json").read_text(encoding="utf-8")
    assert token not in kept
    assert code.replace("-", "") not in kept
    assert json.loads(kept)["pairs"][0]["name"] == "Helper"


def test_a_wrong_token_finds_nothing(home):
    paired("Helper")
    assert pairing.find("not-the-token") is None
    assert pairing.find("") is None
    assert pairing.find("x" * 300) is None


def test_removing_a_program_stops_its_token(home):
    code = pairing.new_code("Helper", now=1_000.0)
    token = pairing.claim("Helper", code, now=1_001.0)
    assert pairing.remove("Helper") is True
    assert pairing.find(token) is None
    assert pairing.listing() == []
    assert pairing.remove("Helper") is False


def test_a_new_pair_replaces_the_old_one_for_the_same_name(home):
    first = pairing.claim("Helper", pairing.new_code("Helper", now=1_000.0), now=1_001.0)
    second = pairing.claim("Helper", pairing.new_code("Helper", now=1_100.0), now=1_101.0)
    assert pairing.find(first) is None
    assert pairing.find(second)["name"] == "Helper"
    assert len(pairing.listing()) == 1


def test_only_the_loopback_addresses_count_as_this_computer():
    assert pairing.is_loopback("127.0.0.1")
    assert pairing.is_loopback("::1")
    assert pairing.is_loopback("localhost")
    assert not pairing.is_loopback("0.0.0.0")
    assert not pairing.is_loopback("192.168.1.20")
    assert not pairing.is_loopback("testclient")
    assert not pairing.is_loopback(None)


# The questions ------------------------------------------------------------


def test_the_program_sees_a_question_in_full_with_its_fingerprint(home, project):
    wait_for(project, edit())
    found = pairing.questions(project, paired())
    assert len(found) == 1
    assert found[0]["fingerprint"] == fingerprint(edit())
    assert "it wants to change plan.md" in found[0]["text"]
    assert "+new" in found[0]["text"]


def test_a_program_with_only_one_right_sees_or_answers_nothing(home, project):
    wait_for(project, edit())
    pair = {"name": "Helper", "rights": ["answer questions"]}
    with pytest.raises(pairing.PairError):
        pairing.questions(project, pair)
    pair = {"name": "Helper", "rights": ["see questions"]}
    digest = fingerprint(edit())
    with pytest.raises(pairing.PairError):
        pairing.answer(project, pair, digest, "allow")


@pytest.mark.parametrize(
    "question",
    [
        command("pytest -q", access="full"),  # Outside the sandbox: the computer, always.
        command("pytest -q", access=""),  # Questions without an access are not for a program.
        {"kind": "conflict", "files": ["plan.md"], "text": "plan.md"},
        {"kind": "settings", "text": "change the key"},
        edit(".env"),  # Secrets and private files are never answered here.
        edit("AGENTS.md"),  # Rules of the project are not for a program either.
    ],
)
def test_questions_a_chat_may_not_answer_are_never_listed(home, project, question):
    wait_for(project, question)
    assert pairing.questions(project, paired()) == []


# The answers --------------------------------------------------------------


def test_allow_once_queues_the_task_and_names_the_program(home, project):
    task = wait_for(project, edit())
    digest = fingerprint(edit())
    message = pairing.answer(project, paired("Helper"), digest, "allow")
    assert message == "Allowed once."
    assert TaskStore().get(task).status != WAITING
    with sqlite3.connect(TaskStore().path) as db:
        origin = db.execute("SELECT answered_by FROM tasks WHERE id = ?", (task,)).fetchone()
    assert origin == ("pair:Helper",)


def test_no_refuses_the_task(home, project):
    task = wait_for(project, edit())
    assert pairing.answer(project, paired(), fingerprint(edit()), "no") == "Refused."
    assert TaskStore().get(task).status == "cancelled"


def test_always_is_never_an_answer(home, project):
    wait_for(project, edit())
    with pytest.raises(pairing.PairError):
        pairing.answer(project, paired(), fingerprint(edit()), "always")


def test_a_bad_fingerprint_is_refused(home, project):
    wait_for(project, edit())
    for bad in ("", "abc", "G" * 64, "../" * 10):
        with pytest.raises(pairing.PairError):
            pairing.answer(project, paired(), bad, "allow")


def test_an_answered_question_is_gone_for_the_next_answer(home, project):
    wait_for(project, edit())
    pair = paired()
    digest = fingerprint(edit())
    pairing.answer(project, pair, digest, "allow")
    with pytest.raises(pairing.PairError, match="changed or is gone"):
        pairing.answer(project, pair, digest, "allow")


def test_a_question_that_changed_is_refused(home, project):
    wait_for(project, edit())
    with pytest.raises(pairing.PairError, match="changed or is gone"):
        pairing.answer(project, paired(), fingerprint(edit("other.md")), "allow")


# The audit log ------------------------------------------------------------


def test_every_answer_and_refusal_is_in_the_audit_log_with_the_name(home, project):
    wait_for(project, edit())
    pair = paired("Helper")
    with pytest.raises(pairing.PairError):
        pairing.answer(project, pair, fingerprint(edit()), "always")
    pairing.answer(project, pair, fingerprint(edit()), "allow")
    lines = pairing.audit_lines()
    actions = [(line["name"], line["action"]) for line in lines]
    assert ("Helper", "refused") in actions
    assert ("Helper", "answered") in actions
    assert ("Helper", "paired") in actions


def test_the_audit_log_never_holds_a_code_or_a_token(home):
    code = pairing.new_code("Helper", now=1_000.0)
    token = pairing.claim("Helper", code, now=1_001.0)
    text = (home / "pairs" / "audit.log").read_text(encoding="utf-8")
    assert code.replace("-", "") not in text
    assert token not in text


def test_a_wrong_code_is_in_the_audit_log(home):
    code = pairing.new_code("Helper", now=1_000.0)
    with pytest.raises(pairing.PairError):
        pairing.claim("Helper", "ZZZZ-ZZZZ" if code != "ZZZZ-ZZZZ" else "YYYY-YYYY", now=1_001.0)
    assert any(line["action"] == "code_wrong" for line in pairing.audit_lines())


# The API routes: run in CI, where the api extra is installed (pip install -e ".[dev,api]") -----


def _client(monkeypatch, root: Path, host: str = "127.0.0.1"):
    """A test client for the local API, from this computer (or another address when asked)."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        pytest.skip('the local API routes need the api extra: pip install -e ".[dev,api]"')
    from anka.api import server

    monkeypatch.setattr(server.server_instance, "root_path", root)
    return TestClient(server.app, client=(host, 50000))


def test_the_routes_refuse_another_address(home, monkeypatch, project):
    client = _client(monkeypatch, project, host="192.168.1.20")
    code = pairing.new_code("Helper")
    response = client.post("/v1/pairs/claim", json={"name": "Helper", "code": code})
    assert response.status_code == 403


def test_a_claim_must_be_json_and_never_from_a_page(home, monkeypatch, project):
    client = _client(monkeypatch, project)
    code = pairing.new_code("Helper")
    as_text = client.post(
        "/v1/pairs/claim",
        content=f'{{"name": "Helper", "code": "{code}"}}',
        headers={"Content-Type": "text/plain"},
    )
    # The framework may refuse the body by its kind before our own check does.
    assert as_text.status_code in (415, 422) and "token" not in as_text.text
    from_page = client.post(
        "/v1/pairs/claim",
        json={"name": "Helper", "code": code},
        headers={"Origin": "http://localhost:3000"},
    )
    assert from_page.status_code == 403


def test_a_paired_program_claims_sees_and_answers_over_the_routes(home, monkeypatch, project):
    client = _client(monkeypatch, project)
    code = pairing.new_code("Helper")
    token = client.post("/v1/pairs/claim", json={"name": "Helper", "code": code}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/v1/questions").status_code == 401
    assert client.get("/v1/questions", headers={"Authorization": "Bearer nope"}).status_code == 401
    wait_for(project, edit())
    listed = client.get("/v1/questions", headers=headers).json()["questions"]
    assert len(listed) == 1 and "it wants to change plan.md" in listed[0]["text"]
    answered = client.post(
        f"/v1/questions/{listed[0]['fingerprint']}/answer",
        json={"verb": "allow"},
        headers=headers,
    )
    assert answered.status_code == 200 and answered.json()["message"] == "Allowed once."
    assert (
        client.post(
            f"/v1/questions/{listed[0]['fingerprint']}/answer",
            json={"verb": "always"},
            headers=headers,
        ).status_code
        == 403
    )


def test_the_claim_route_limits_the_claims(home, monkeypatch, project):
    client = _client(monkeypatch, project)
    for number in range(pairing.CLAIM_LIMIT):
        client.post("/v1/pairs/claim", json={"name": f"P{number}", "code": "ZZZZ-ZZZZ"})
    response = client.post("/v1/pairs/claim", json={"name": "P9", "code": "ZZZZ-ZZZZ"})
    assert response.status_code == 429


def test_without_the_api_extra_no_code_is_made(home, monkeypatch):
    from typer.testing import CliRunner

    from anka.cli import pair_cmd

    monkeypatch.setattr(pairing, "api_installed", lambda: False)
    result = CliRunner().invoke(pair_cmd.build(), ["Helper", "--yes"])
    assert result.exit_code != 0
    assert 'pip install "anka-code[api]"' in pairing.needs_api_text()
    assert not (home / "pairs" / "pairs.json").exists()  # No code was made.
    assert pairing.listing() == []


def test_the_install_line_is_plain_in_english(home):
    language.use("en")
    assert pairing.needs_api_text().endswith('pip install "anka-code[api]"')
