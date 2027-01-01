# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""English words for the Turkish words of a request, so that code named in English is found.

Code is mostly named in English while a request may be Turkish: "indirim kodu nerede
denetleniyor" should find apply_discount_code. Each Turkish word is matched by its longest known
root (indirimleri -> indirim), with Turkish letters folded (ş -> s), so endings do not matter.
Only the roots below are known; a word that is not there adds nothing.
"""

from __future__ import annotations

import re
from typing import Dict, FrozenSet, Iterable, Set, Tuple

# Things: safe to look for in names.
NOUNS: Dict[str, Tuple[str, ...]] = {
    "adres": ("address",),
    "anahtar": ("key",),
    "arac": ("tool",),
    "arama": ("search",),
    "arayuz": ("interface", "ui"),
    "ayar": ("settings", "config"),
    "baglanti": ("connection", "link"),
    "bellek": ("memory",),
    "bildirim": ("notification", "notify"),
    "bilgisayar": ("computer", "machine"),
    "cevap": ("answer", "response"),
    "ceviri": ("translation", "translate"),
    "dal": ("branch",),
    "degisiklik": ("change", "diff"),
    "denetim": ("check", "audit"),
    "dil": ("language",),
    "depo": ("storage", "store", "repository"),
    "dizin": ("directory", "index"),
    "dosya": ("file",),
    "dugme": ("button",),
    "eposta": ("email", "mail"),
    "fatura": ("invoice", "bill"),
    "fiyat": ("price",),
    "gecmis": ("history",),
    "giris": ("login", "input", "sign"),
    "gorev": ("task", "job"),
    "gorsel": ("image", "picture"),
    "gunluk": ("log",),
    "guvenlik": ("security",),
    "hata": ("error", "bug", "fail"),
    "hesap": ("account",),
    "indirim": ("discount", "coupon"),
    "istek": ("request",),
    "istemci": ("client",),
    "izin": ("permission", "allow"),
    "kargo": ("shipping",),
    "kategori": ("category",),
    "klasor": ("folder", "directory"),
    "kod": ("code",),
    "komut": ("command",),
    "kullanici": ("user",),
    "kuyruk": ("queue",),
    "liste": ("list",),
    "menu": ("menu",),
    "mesaj": ("message",),
    "musteri": ("customer", "client"),
    "odeme": ("payment", "pay"),
    "onbellek": ("cache",),
    "oturum": ("session",),
    "pano": ("clipboard", "board"),
    "para": ("money", "currency"),
    "parola": ("password",),
    "pencere": ("window",),
    "proje": ("project",),
    "resim": ("image", "picture"),
    "saat": ("time", "clock"),
    "sayfa": ("page",),
    "sepet": ("cart", "basket"),
    "sifre": ("password",),
    "siparis": ("order",),
    "sunucu": ("server",),
    "sure": ("duration", "timeout", "expire"),
    "surum": ("version",),
    "tablo": ("table",),
    "tarih": ("date",),
    "tema": ("theme",),
    "toplam": ("total", "sum"),
    "urun": ("product", "item"),
    "uyari": ("warning", "alert"),
    "veri": ("data",),
    "veritaban": ("database",),
    "vergi": ("tax",),
    "yanit": ("response", "reply"),
    "yetki": ("auth", "authorization", "role"),
    "yol": ("path", "route"),
}

# Acts: they help a description match, but they name too much to look for alone in names.
VERBS: Dict[str, Tuple[str, ...]] = {
    "baslat": ("start", "launch"),
    "birlestir": ("merge", "join"),
    "calistir": ("run", "execute"),
    "degistir": ("change", "update"),
    "denetle": ("check", "validate"),
    "dogrula": ("validate", "verify"),
    "durdur": ("stop",),
    "ekle": ("add", "insert"),
    "geri al": ("undo",),
    "getir": ("get", "fetch"),
    "goster": ("show", "display", "render"),
    "gonder": ("send", "post"),
    "guncelle": ("update",),
    "hesapla": ("calculate", "compute"),
    "indir": ("download",),
    "kaydet": ("save", "store"),
    "kontrol": ("check",),
    "kopyala": ("copy",),
    "oku": ("read", "load"),
    "sakla": ("store", "save", "keep"),
    "sil": ("delete", "remove"),
    "sirala": ("sort", "order"),
    "tasi": ("move",),
    "yaz": ("write",),
    "yukle": ("load", "upload", "install"),
    "zamanla": ("schedule",),
}

KNOWN: FrozenSet[str] = frozenset(NOUNS) | frozenset(VERBS)
FOLD = str.maketrans("çğıöşüâîû", "cgiosuaiu")
WORD = re.compile(r"[^\W\d_]+")
SHORT_ROOT = 3  # A root this short matches only with a short ending: kodu, kodlar, dili.
SHORT_ENDING = 5


def fold(word: str) -> str:
    """Lower case with Turkish letters made plain: İndirim and indirim, şifre and sifre meet."""
    return word.replace("İ", "i").replace("I", "ı").lower().translate(FOLD).replace("\u0307", "")


SOFT = {"k": "g", "p": "b", "t": "d"}  # Before an ending: degisiklik, degisikligi.


def _root(word: str, roots: Iterable[str]) -> str:
    best = ""
    for root in roots:
        soft = root[:-1] + SOFT[root[-1]] if root[-1] in SOFT else root
        if len(root) > len(best) and (word.startswith(root) or word.startswith(soft)):
            if len(root) <= SHORT_ROOT and len(word) - len(root) > SHORT_ENDING:
                continue
            best = root
    return best


# Words of a Turkish request that name nothing in code; left out so that they do not find the
# project's own Turkish texts.
COMMON = frozenset(
    "acaba ama bana ben beni bir biraz bitince bu bunu burada daha gibi hangi hem icin ile "
    "kadar nasil ne neden nerde nerede nereye niye olan olarak once sen simdi son sonra su "
    "sunu tum ve veya var yani yok zaman".split()
)


def turkish_only(text: str) -> Set[str]:
    """The words of the text, folded, that are Turkish: known roots and common words."""
    found: Set[str] = set()
    folded = fold(text)
    for phrase in (key for key in KNOWN if " " in key):
        if phrase in folded:
            found.update(phrase.split())
    single = [key for key in KNOWN if " " not in key]
    for word in WORD.findall(folded):
        if word in COMMON or _root(word, single):
            found.add(word)
    return found


def english_words(text: str, acts: bool = True) -> Set[str]:
    """The English words for the Turkish words of the text; with acts, the verbs' too."""
    table: Dict[str, Tuple[str, ...]] = dict(NOUNS)
    if acts:
        table.update(VERBS)
    found: Set[str] = set()
    folded = fold(text)
    for phrase in (key for key in table if " " in key):
        if phrase in folded:
            found.update(table[phrase])
    single = [key for key in KNOWN if " " not in key]
    for word in WORD.findall(folded):
        # The longest root of either kind decides: indirim is a thing, indir an act, and
        # hesapla an act though hesap is a thing.
        root = _root(word, single)
        if root in table:
            found.update(table[root])
    return found
