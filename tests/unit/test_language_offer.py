# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The first-start language: the computer's own setting, and one offer for a typed sentence."""

import pytest

from anka.cli import language


@pytest.mark.parametrize(
    ("sentence", "code"),
    [
        ("bu proje ne için var, nasıl çalışır?", "tr"),
        ("Bu klasörde ne var?", "tr"),
        ("was ist in diesem Projekt und wie kann ich es nicht ändern", "de"),
        ("¿qué hay en este proyecto? puedes decirme por favor", "es"),
        ("comment ça marche, est-ce que les tests passent ?", "fr"),
        ("Привет, что в этом проекте?", "ru"),
        ("这个项目里有什么", "zh"),
        ("このプロジェクトには何がありますか", "ja"),
        ("이 프로젝트에는 무엇이 있나요", "ko"),
        ("what is in this project, and how can I run the tests?", "en"),
    ],
)
def test_a_sentence_names_its_language(sentence, code):
    assert language.guess(sentence) == code


@pytest.mark.parametrize("sentence", ["ok", "src/main.py", "git status", "/help"])
def test_an_unclear_sentence_names_none(sentence):
    assert language.guess(sentence) == ""


def test_the_english_system_on_a_mac_asks_the_system_too(monkeypatch):
    """A terminal may say LANG=en_US while the computer is set to Turkish."""
    monkeypatch.delenv("ANKA_LANG", raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_MESSAGES", raising=False)
    monkeypatch.setattr(language.sys, "platform", "darwin")

    class Done:
        stdout = '(\n    "tr-TR",\n    "en-US"\n)'

    monkeypatch.setattr(language.subprocess, "run", lambda *a, **k: Done())
    assert language._system_language() == "tr"


def test_a_chosen_language_is_kept_and_offered_once(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    assert not language.saved_choice()
    assert not language.offer_asked()
    language.mark_offer_asked()
    assert language.offer_asked()
    language.save("de")
    assert language.saved_choice()


def test_every_offer_is_written_in_its_own_language():
    assert set(language.SWITCH_OFFER) == set(language.LANGUAGES)
