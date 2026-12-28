# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Everyday sentences that name one console command, in Turkish and English, with or without
Turkish letters ("degisiklikleri kaydet" is "değişiklikleri kaydet").

A sentence is known only when it is one of the phrases below after folding: no word more, no
word less. A work request such as "save this change to the file config.py" is then never taken
for the command, and goes to the model as before. A sentence with two wishes is split at its
full stops and "then" (see split_parts); each half must be known by itself, else the whole goes on.
"""

import re
from typing import Dict, List, Optional, Tuple

# The actions whose answer is shown at once while the agent works, and never queued behind it.
BESIDE = frozenset({"usage", "diff", "away", "phone", "status", "stop_all"})

# Words that a person adds at the end of a sentence; they change nothing in what is asked.
POLITE_END = ("lütfen", "please", "pls", "şimdi", "now")

_TURKISH = str.maketrans(
    {"ı": "i", "ğ": "g", "ş": "s", "ö": "o", "ü": "u", "ç": "c", "â": "a", "î": "i", "û": "u"}
)
_PUNCTUATION = re.compile(r"[\s?.!,;:…]+")
_CONNECTOR = re.compile(
    r"^(?:and then|then|sonra|ardından|ardindan|ve sonra|sonrasında|sonrasinda)\s+", re.I
)
_SPLIT = re.compile(
    r"[.?!;]+\s*|\s*,?\s+(?:and then|then|sonra|ardından|ardindan|ve sonra|sonrasında|sonrasinda)\s+",
    re.I,
)


def fold(text: str) -> str:
    """The sentence in plain lower case letters, without apostrophes, marks at the end or polite words."""
    text = text.replace("İ", "i").replace("I", "i").replace("’", "'").replace("'", "")
    line = _PUNCTUATION.sub(" ", text.lower().translate(_TURKISH)).strip()
    for word in POLITE_END:
        folded = fold_word(word)
        if line.endswith(" " + folded):
            line = line[: -len(folded) - 1].rstrip()
            break
    return line


def fold_word(text: str) -> str:
    return _PUNCTUATION.sub(" ", text.replace("I", "i").lower().translate(_TURKISH)).strip()


# Turkish undo sentences: a time word, then what was done, then "geri al" ("take back").
# "son commit'i geri al" is not among them: that names a commit, so it stays a request.
_UNDO_WHEN = ("", "az önce", "az önceki", "biraz önce", "demin", "en son", "son")
_UNDO_WHAT = (
    "",
    "yaptığını",
    "yaptığın",
    "yaptıklarını",
    "değişikliği",
    "değişikliğini",
    "değişiklikleri",
    "işi",
    "işini",
)
_UNDO_TURKISH = tuple(
    dict.fromkeys(
        " ".join(part for part in (when, what, "geri al") if part)
        for when in _UNDO_WHEN
        for what in _UNDO_WHAT
    )
)

# The phrases of each action: (the console action, its argument, the sentences that mean it).
# Written with Turkish letters; the matching folds both sides, so either spelling is the same.
_PHRASES: List[Tuple[str, str, Tuple[str, ...]]] = [
    (
        "phone_stop",
        "",
        (
            "telefon bağlantısını kapat",
            "turn the phone link off",
            "stop the phone link",
        ),
    ),
    (
        "retry",
        "",
        (
            "başarısız adımı tekrar dene",
            "retry the failed step",
            "try the failed step again",
        ),
    ),
    (
        "bug_report",
        "",
        (
            "hata raporu yaz",
            "bug raporu hazırla",
            "write a bug report",
        ),
    ),
    (
        "diff_tool",
        "",
        (
            "fark aracını değiştir",
            "change the diff tool",
        ),
    ),
    (
        "commit",
        "",
        (
            "bu değişikliği kaydet",
            "değişikliği kaydet",
            "değişiklikleri kaydet",
            "bu değişiklikleri kaydet",
            "değişikliği commit et",
            "değişiklikleri commit et",
            "bu değişikliği commit et",
            "bu değişiklikleri commit et",
            "bunu commit et",
            "değişiklikleri commit eder misin",
            "save this change",
            "save these changes",
            "save my changes",
            "save the changes",
            "commit this",
            "commit this change",
            "commit these changes",
            "commit my changes",
            "commit the changes",
            "can you commit this",
        ),
    ),
    (
        "pr",
        "",
        (
            "pull request aç",
            "bir pull request aç",
            "pull request açar mısın",
            "pull request açabilir misin",
            "pull request oluştur",
            "pull request hazırla",
            "değişiklikler için pull request aç",
            "pr aç",
            "open a pull request",
            "open pull request",
            "open a PR",
            "create a pull request",
            "create a PR",
            "make a pull request",
            "can you open a pull request",
        ),
    ),
    (
        "phone",
        "",
        (
            "bunu telefonumdan nasıl görebilirim",
            "telefonumdan nasıl görebilirim",
            "bunu telefonumda nasıl görebilirim",
            "bunu telefondan nasıl görebilirim",
            "telefondan nasıl bakabilirim",
            "bunu telefonumdan görmek istiyorum",
            "bunu telefonumda göster",
            "telefonumda göster",
            "how do I see this on my phone",
            "how can I see this on my phone",
            "how do i view this on my phone",
            "show this on my phone",
            "can I see this on my phone",
        ),
    ),
    (
        "usage",
        "",
        (
            "ne kadar harcadım",
            "ne kadar para harcadım",
            "bu ne kadara mal oldu",
            "bu kaça mal oldu",
            "bu ne kadar tuttu",
            "how much did this cost",
            "how much did it cost",
            "what did this cost",
            "how much have I spent",
            "how much did I spend",
            "how much did this cost me",
        ),
    ),
    (
        "stop_all",
        "",
        (
            "her şeyi durdur",
            "hepsini durdur",
            "bütün işleri durdur",
            "tüm işleri durdur",
            "her şeyi bırak",
            "stop everything",
            "stop it all",
            "stop all",
            "stop all work",
            "stop all the work",
        ),
    ),
    (
        "model",
        "",
        (
            "modeli değiştir",
            "model değiştir",
            "modeli değiştirmek istiyorum",
            "model değiştirmek istiyorum",
            "başka bir model kullan",
            "başka model seç",
            "change the model",
            "switch the model",
            "switch model",
            "change model",
            "i want to change the model",
            "use another model",
            "pick another model",
        ),
    ),
    (
        "language",
        "tr",
        (
            "dili türkçe yap",
            "dili türkçeye çevir",
            "türkçeye geç",
            "dili türkçe yapar mısın",
            "switch to turkish",
            "change the language to turkish",
            "set the language to turkish",
            "use turkish",
        ),
    ),
    (
        "language",
        "en",
        (
            "dili ingilizce yap",
            "ingilizceye geç",
            "dili ingilizceye çevir",
            "switch to english",
            "change the language to english",
            "set the language to english",
            "use english",
        ),
    ),
    (
        "undo",
        "",
        (
            "bunu geri al",
            "take it back",
            "take that back",
            "undo that",
            "undo",
            "undo the last change",
            "undo what you did",
            "take back the last change",
            "undo your last change",
            "undo your last changes",
            "undo the last edit",
            "undo your last edit",
            "undo your changes",
            "undo what you just did",
            "undo what you changed",
            "take back what you did",
            "revert the last change",
            "revert your last change",
            "put it back how it was",
            "put it back the way it was",
            "put that back how it was",
            "put that back the way it was",
            "put them back how they were",
            "put it back as it was",
        )
        + _UNDO_TURKISH,
    ),
    (
        "diff",
        "",
        (
            "ne değiştirdin",
            "neyi değiştirdin",
            "ne değişti",
            "neler değişti",
            "hangi dosyaları değiştirdin",
            "değişiklikleri göster",
            "what did you change",
            "what changed",
            "what have you changed",
            "show me the changes",
            "which files did you change",
        ),
    ),
    (
        "test",
        "",
        (
            "testleri çalıştır",
            "testleri çalıştırır mısın",
            "testleri çalıştırabilir misin",
            "testleri koş",
            "run the tests",
            "run tests",
            "run the test suite",
            "run all tests",
            "can you run the tests",
        ),
    ),
    (
        "away",
        "",
        (
            "ne kaçırdım",
            "ne kaçırmışım",
            "ben yokken ne oldu",
            "benim yokken ne oldu",
            "ben yokken neler oldu",
            "what did I miss",
            "what did i miss while i was away",
            "what happened while I was away",
            "what happened while I was gone",
            "catch me up",
        ),
    ),
    (
        "status",
        "",
        (
            "hangi modeli kullanıyorum",
            "şu an hangi model kullanılıyor",
            "which model am I using",
            "which model is this",
            "what model am i using",
        ),
    ),
]

EXACT: Dict[str, Tuple[str, str]] = {}
for _name, _argument, _sentences in _PHRASES:
    for _sentence in _sentences:
        _key = fold(_sentence)
        assert _key not in EXACT, _key  # Two actions never claim one sentence.
        EXACT[_key] = (_name, _argument)


def pick(text: str) -> Optional[Tuple[str, str]]:
    """The console action and its argument for one everyday sentence, or None."""
    return EXACT.get(fold(text))


def split_parts(text: str) -> List[str]:
    """The wishes of a sentence with two or more: at full stops, and before "then". Else []."""
    parts = []
    for piece in _SPLIT.split(text.strip()):
        piece = _CONNECTOR.sub("", piece.strip()).strip()
        if piece:
            parts.append(piece)
    return parts if len(parts) >= 2 else []
