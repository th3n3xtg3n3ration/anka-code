# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Use the answer here needs an open conversation: without one the answer would go nowhere shown."""

from types import SimpleNamespace

import pytest

from anka.desktop import api as api_module


def test_use_the_answer_without_a_conversation_is_refused_before_anything_is_sent(
    tmp_path, monkeypatch
):
    box = api_module.Api.__new__(api_module.Api)
    monkeypatch.setattr(box, "_project", lambda args: SimpleNamespace(root=tmp_path), raising=False)
    calls = []
    monkeypatch.setattr(box, "_lagari_call", lambda *a, **k: calls.append(a) or {})
    with pytest.raises(api_module.Refused):
        box._lagari_here({"run": "2", "session": ""})
    assert calls == []
