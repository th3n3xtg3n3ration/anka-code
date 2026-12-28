# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about sources, notes, rules and skills: what they mean, and what is no sentence."""

import pytest

from anka.cli import actions
from anka.cli.plain_words import pick

EXAMPLES = [
    ("let a web service start work here", ("webcall", "")),
    ("commit task-0123456789", ("queue_commit", "task-0123456789")),
    ("task-0123456789'i commit'le", ("queue_commit", "task-0123456789")),
    ("bu projeyi bir web servisinden çağır", ("webcall", "")),
    ("use the knowledge base kb for this project", ("knowledge_use", "kb")),
    ("bu projede kb bilgi bankasını kullan", ("knowledge_use", "kb")),
    ("stop using the knowledge base", ("knowledge_stop", "")),
    ("bilgi bankasını kullanmayı bırak", ("knowledge_stop", "")),
    ("sync my notes with ~/Drive/anka", ("sync", "~/Drive/anka")),
    ("sync my notes and skills to /Volumes/Sync/anka", ("sync", "/Volumes/Sync/anka")),
    ("sync my notes", ("sync", "")),
    ("notlarımı ~/Drive/anka ile eşitle", ("sync", "~/Drive/anka")),
    ("do this in stages", ("stages", "")),
    (
        "do this in stages: fix the cart and then test it",
        ("stages", "fix the cart and then test it"),
    ),
    ("bunu aşama aşama yap: sepet toplamını düzelt", ("stages", "sepet toplamını düzelt")),
    ("add this folder /Users/me/docs", ("sources_add", "/Users/me/docs")),
    ("show the plugin pages", ("views_list", "")),
    ("list my plugin panels", ("views_list", "")),
    ("eklentilerin sayfalarını göster", ("views_list", "")),
    ("open the plugin page tools:counter", ("views_open", "tools:counter")),
    ("eklenti sayfasını aç tools:counter", ("views_open", "tools:counter")),
    ("show the plugin panel tools:status", ("views_panel", "tools:status")),
    ("eklenti panelini göster tools:status", ("views_panel", "tools:status")),
    ("put the plugin command tools:summary in the box", ("views_run", "tools:summary")),
    ("eklenti komutu tools:summary kutuya yaz", ("views_run", "tools:summary")),
    ("Add this folder as a source: ~/notes", ("sources_add", "~/notes")),
    ("add this page as a source https://example.org/a", ("sources_add", "https://example.org/a")),
    ("bu klasörü kaynak olarak ekle /tmp/x", ("sources_add", "/tmp/x")),
    ("full screen", ("fullscreen", "")),
    ("show the chat full screen", ("fullscreen", "")),
    ("tam ekran", ("fullscreen", "")),
    ("sohbeti tam ekranda göster", ("fullscreen", "")),
    (
        "bu sayfayı kaynak olarak ekle https://example.org/a",
        ("sources_add", "https://example.org/a"),
    ),
    ("search my sources for cart total", ("sources_find", "cart total")),
    ("kaynaklarımda ara: fiyat", ("sources_find", "fiyat")),
    ("search my sources", ("sources_list", "")),
    ("what do you remember about me?", ("memory_about", "")),
    ("benim hakkımda ne biliyorsun", ("memory_about", "")),
    ("forget that", ("memory_forget", "")),
    ("forget that: the old price", ("memory_forget", "the old price")),
    ("bunu unut", ("memory_forget", "")),
    ("remember this for all my projects: short answers", ("remember_all", "short answers")),
    ("bunu tüm projelerimde hatırla: kısa yaz", ("remember_all", "kısa yaz")),
    ("load the rule style-guide", ("rule", "style-guide")),
    ("stil-rehberi kuralını yükle", ("rule", "stil-rehberi")),
    ("add this skill /tmp/skill", ("skill_add", "/tmp/skill")),
    ("bu beceriyi ekle ~/skills/x", ("skill_add", "~/skills/x")),
    ("write a project overview", ("overview", "")),
    ("proje genel bakışı yaz", ("overview", "")),
    ("use the guidance at https://example.org/g", ("guidance_add", "https://example.org/g")),
    (
        "şu adresteki yönergeyi kullan https://example.org/g",
        ("guidance_add", "https://example.org/g"),
    ),
]

# Near misses: a normal request, which the model answers as before.
NEAR_MISSES = [
    "add a folder for tests",
    "add this folder to the project",
    "add this folder as a source",  # no path: the model asks, the console does not guess
    "add this page",
    "what do you know about Python?",
    "forget the password",
    "remember this",
    "load the rule",
    "load the rule two words",
    "search the web for cart",
    "bu klasörü temizle",
    "add this skill",
    "kaynaklarımda",
    "tarih-kuralını yükle",  # a rule name with a hyphen is one word; this sentence has none
    "I remember the cart bug from last week",
    "a web service broke, fix it",
    "answer the question faster",  # the thing answered is not named: a normal request
    "make the tests faster",
    "how do I use fast mode",
    "explain fast mode",
    "hızlı kip nedir",
    "choose a model for my tests",
    "pick a model for the review",
    "which model is best for Python",
    "which stronger model is best for Python",
    "make it full screen",  # the window, not the chat
    "full screen the picture of the cart",
    "tam ekran yap",
]


@pytest.mark.parametrize("text, expected", EXAMPLES)
def test_a_plain_sentence_means_its_command(text, expected):
    assert pick(text) == expected


@pytest.mark.parametrize("text", NEAR_MISSES)
def test_a_near_miss_is_a_normal_request(text):
    assert pick(text) is None


def test_every_picked_action_is_a_console_action():
    for _text, (name, _argument) in EXAMPLES:
        assert name in actions.ACTIONS, name


def test_the_actions_that_change_something_ask_first():
    assert actions.kind_of("remember_all")[0] == actions.ASK
    # Forgetting asks which note itself, unless the words name one; removal stays reversible.
    assert actions.kind_of("memory_forget")[0] == actions.SHOW
    assert actions.kind_of("remember_all")[0] == actions.ASK


def test_the_new_actions_are_not_named_to_the_model():
    offered = actions.offered()
    for name in ("sources_add", "memory_forget", "remember_all", "rule", "guidance_add"):
        assert name not in offered


def test_a_sentence_never_gets_a_path_that_is_not_a_path():
    assert pick("add this skill to the team") is None
    assert pick("add this folder for the report: /tmp") is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("write a bug report", ("bug_report", "")),
        ("Hata raporu hazırla", ("bug_report", "")),
        ("what changed in version 0.37.0?", ("changes", "0.37.0")),
        ("0.36 sürümünde neler değişti?", ("changes", "0.36")),
        ("What is new in the last release?", ("changes", "")),
        ("son sürümde ne yeni?", ("changes", "")),
        ("are any of my settings outdated?", ("outdated", "")),
        ("ayarlarımdan eski varsayılan kalan var mı?", ("outdated", "")),
        ("which models can I choose?", ("models", "")),
        ("hangi modelleri seçebilirim?", ("models", "")),
        ("take over my Kiro settings", ("kiro_import", "")),
        ("kiro ayarlarımı al", ("kiro_import", "")),
        ("send feedback: the console is great", ("feedback", "the console is great")),
        ("yapımcılara geri bildirim: konsol çok iyi", ("feedback", "konsol çok iyi")),
        ("write more to the log", ("setting", "log_detail info")),
        ("günlüğe daha az yaz", ("setting", "log_detail errors")),
        ("answer faster", ("faster_answers", "fast")),
        ("make the answers faster", ("faster_answers", "fast")),
        ("use fast mode", ("faster_answers", "fast")),
        ("daha hızlı cevap ver", ("faster_answers", "fast")),
        ("yanıtları hızlandır", ("faster_answers", "fast")),
        ("choose a model for me", ("model_auto", "")),
        ("benim için bir model seç", ("model_auto", "")),
        ("which stronger model is asked for hard decisions?", ("stronger_show", "models.stronger")),
        ("hangi daha güçlü model soruluyor?", ("stronger_show", "models.stronger")),
    ],
)
def test_a_sentence_about_ankas_own_setup_means_its_command(text, expected):
    assert pick(text) == expected
    assert expected[0] in actions.ACTIONS


@pytest.mark.parametrize(
    "text",
    [
        "report the bug in cart.py",
        "the bug report template is wrong, fix it",
        "write a bug report form for the site",
        "what changed in my files",
        "what changed in cart 2.0 api",
        "write the changelog entry for my change",
        "which model is best for Python",
        "which models can I choose in the admin page",
        "show me the models in models.py",
        "what does Kiro do",
        "give me feedback on my code",
        "add a feedback: button to the page",
        "write more to the log in server.py",
        "which setting controls the budget",
        "hata mesajını hazırla",
    ],
)
def test_a_request_about_the_projects_code_is_not_ankas_setup(text):
    assert pick(text) is None


def test_the_new_sentences_ask_or_show_as_their_commands_do():
    # /model auto changes the model, so it asks first; /effort fast asks the price itself.
    assert actions.kind_of("model_auto")[0] == actions.ASK
    assert actions.kind_of("faster_answers")[0] == actions.SHOW
    assert actions.kind_of("stronger_show")[0] == actions.SHOW


@pytest.mark.parametrize(
    "line,expected",
    [
        ("ask the tests session why login fails", ("session_ask", "tests :: why login fails")),
        (
            "testler oturumuna sor: giriş neden bozuk",
            ("session_ask", "testler :: giriş neden bozuk"),
        ),
        (
            "give the docs session this work: write the README",
            ("session_give", "docs :: write the README"),
        ),
        ("belgeler oturumuna şu işi ver: README yaz", ("session_give", "belgeler :: README yaz")),
    ],
)
def test_talk_between_sessions_is_a_plain_sentence(line, expected):
    assert pick(line) == expected


@pytest.mark.parametrize("line", ["ask the tests session", "ask the user a question"])
def test_talk_without_a_text_is_not_a_plain_sentence(line):
    assert pick(line) is None


@pytest.mark.parametrize(
    "text",
    [
        "sync my notes with the team",  # Not a folder: a normal request.
        "notlarımı ile eşitle",
        "sync the project to GitHub",
        "I want the work done in parts",
    ],
)
def test_near_misses_stay_normal_requests(text):
    assert pick(text) is None


def test_sync_and_stages_are_console_actions_that_ask_first():
    assert actions.ACTIONS["sync"].kind == actions.ASK
    assert actions.ACTIONS["sync"].takes is True
    assert actions.ACTIONS["stages"].kind == actions.ASK
    assert actions.describe("sync", "~/Drive/anka") == "/sync ~/Drive/anka"


@pytest.mark.parametrize(
    "line,expected",
    [
        ("start a session that writes the docs", ("session_start", "writes the docs")),
        ("belgeleri yazan bir oturum başlat", ("session_start", "belgeleri yazan")),
        ("stop the docs session", ("session_stop", "docs")),
        ("belge oturumunu durdur", ("session_stop", "belge")),
        ("rename the docs session to Belge", ("session_rename", "docs :: Belge")),
        ("belge oturumunun adını Yazar yap", ("session_rename", "belge :: Yazar")),
    ],
)
def test_background_sessions_are_plain_sentences(line, expected):
    assert pick(line) == expected


def test_background_session_words_go_to_the_commands_with_the_right_rights():
    assert actions.describe("session_start", "writes the docs") == "/start writes the docs"
    assert actions.describe("session_stop", "docs") == "/stop docs"
    assert actions.describe("session_rename", "docs :: Belge") == "/rename-session docs :: Belge"
    assert actions.ACTIONS["session_start"].kind == actions.SHOW


@pytest.mark.parametrize(
    "line,expected",
    [
        ("go on with this conversation in Telegram", ("chat_handover", "Telegram")),
        ("bu konuşmaya Telegram'dan devam et", ("chat_handover", "Telegram")),
        ("stop here", ("chat_handover_stop", "stop")),
        ("burada dur", ("chat_handover_stop", "stop")),
    ],
)
def test_carrying_a_conversation_on_in_a_chat_is_a_plain_sentence(line, expected):
    assert pick(line) == expected
    assert actions.describe(expected[0], expected[1]).startswith("/handover")


@pytest.mark.parametrize(
    "line,expected",
    [
        (
            "send this to all open conversations: who ran the tests?",
            ("session_all", "who ran the tests?"),
        ),
        (
            "bunu açık konuşmaların hepsine gönder: testleri kim çalıştırdı",
            ("session_all", "testleri kim çalıştırdı"),
        ),
    ],
)
def test_one_question_to_all_open_conversations_is_a_plain_sentence(line, expected):
    assert pick(line)[0] == expected[0]
    assert actions.describe("session_all", pick(line)[1]).startswith("/broadcast ")


@pytest.mark.parametrize(
    "sentence, action",
    [
        ("Try the site", "site_check"),
        ("sitemi test et", "site_check"),
        ("connect my phone", "phone"),
        ("telefonumu bağla", "phone"),
        ("Which company rules hold?", "company"),
        ("şirket kuralları neler", "company"),
        ("sesli yazmak istiyorum", "voice_start"),
        ("I want to speak instead of typing", "voice_start"),
        ("save the last answer as a picture", "copy_picture"),
        ("son cevabı resim olarak kaydet", "copy_picture"),
    ],
)
def test_the_sentences_the_readme_and_a_user_would_say(sentence, action):
    assert pick(sentence)[0] == action


@pytest.mark.parametrize(
    "request_", ["try the site with a new header", "write the company rules page", "sesli yaz: a"]
)
def test_a_longer_sentence_stays_a_request(request_):
    assert pick(request_) is None
