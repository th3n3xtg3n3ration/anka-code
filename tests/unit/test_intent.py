"""Requests must never start a code change by accident."""

import pytest

from anka.intent import IntentCategory, IntentRouter


@pytest.mark.parametrize(
    "prompt",
    [
        "Python nedir?",
        "Bu kod ne yapıyor?",
        "Bu proje hakkında bilgi ver",
        "Testler neden başarısız?",
        "Nasıl yeni bir dosya oluştururum?",
        "Yazılım mimarisini açıkla",
        "Hangi dizinde testler var?",
        "yapay zeka",
        "teşekkürler",
        "What does this file do?",
        "How do I create a project?",
        "Explain the build directory",
        "Is there a test for the router?",
        "Which files would you change?",
        "",
    ],
)
def test_questions_are_conversation(prompt):
    assert IntentRouter().classify(prompt).category is IntentCategory.CHAT


@pytest.mark.parametrize(
    "prompt",
    [
        "Giriş sayfası oluştur",
        "GİRİŞ HATASINI DÜZELT",
        "hatayi duzelt",
        "Şu hatayı düzeltir misin?",
        "@anka/cli/shell.py dosyasına test ekle",
        "Neden çöküyor bak ve düzelt",
        "bana bir hesap makinesi yap",
        "README dosyasını güncellemek istiyorum",
        "Fix the scheduler",
        "please add a test for the router",
        "Can you rename this function?",
        "fix why it crashes",
    ],
)
def test_instructions_are_coding_tasks(prompt):
    assert IntentRouter().classify(prompt).category is IntentCategory.CODING
