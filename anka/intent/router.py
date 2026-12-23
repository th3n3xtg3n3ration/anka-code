"""Route a request to conversation or to a workspace change.

Classification is local and conservative: starting a code change by mistake is
far more disruptive than answering a request in words, so ambiguous input is
treated as conversation. ``/task`` and ``/ask`` override the decision.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import List

# Matching happens on folded text, so "düzelt", "DÜZELT", and "duzelt" are equal.
TURKISH_VERBS = (
    "cevir|cikar|degistir|donustur|duzelt|duzenle|ekle|entegre et|gelistir|gider|guncelle|"
    "hallet|hazirla|iyilestir|kaldir|kodla|kur|olustur|onar|optimize et|refactor et|sil|"
    "tamamla|tasarla|tasi|temizle|uret|uygula|yap|yaz|yenile"
)
# Imperatives and polite requests only; "yapıyor" and "yazılım" must not match.
TURKISH_REQUEST = re.compile(
    rf"\b(?:{TURKISH_VERBS})"
    r"(?:y?[iu]n(?:[iu]z)?|[aeiu]?r|m[ae]k|m[ae]m|[ae]l[i]m|s[ae]n[ae]|[iu]ver|y?[ae]bilir)?\b"
)
TURKISH_IMPERATIVE_END = re.compile(
    rf"\b(?:{TURKISH_VERBS})(?:y?[iu]n(?:[iu]z)?|[ae]l[i]m|s[ae]n[ae])?$"
)
ENGLISH_VERBS = (
    "add|apply|build|bump|change|clean|convert|create|delete|develop|edit|extend|extract|fix|"
    "generate|implement|improve|insert|make|migrate|modify|move|optimize|refactor|remove|rename|"
    "repair|replace|resolve|rewrite|scaffold|simplify|split|update|upgrade|write"
)
ENGLISH_REQUEST = re.compile(rf"\b(?:{ENGLISH_VERBS})\b")
ENGLISH_START = re.compile(rf"^(?:please |now |then |also )*(?:{ENGLISH_VERBS})\b")
QUESTION = re.compile(
    r"\b(?:acikla|anlat|hakkinda|hangi|hangisi|kac|karsilastir|kim|ne|neden|nedir|neler|nerede|"
    r"neresi|nasil|nicin|niye|ozetle|oner|fark|farki|"
    r"compare|describe|difference|explain|how|recommend|summarize|what|whats|when|where|which|who|"
    r"why|does|did|is|are|was|should)\b"
)


class IntentCategory(Enum):
    CHAT = "CHAT"
    CODING = "CODING"


@dataclass
class IntentDecision:
    """Where a request goes."""

    category: IntentCategory
    target: str


def fold(text: str) -> str:
    """Lowercase and strip diacritics, including the Turkish dotless i."""
    decomposed = unicodedata.normalize("NFKD", text.replace("ı", "i").lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


class IntentRouter:
    """Classify input as CHAT or CODING without a model request."""

    def classify(self, user_prompt: str) -> IntentDecision:
        coding = self._requests_change(user_prompt)
        category = IntentCategory.CODING if coding else IntentCategory.CHAT
        return IntentDecision(category=category, target=user_prompt)

    @staticmethod
    def _requests_change(user_prompt: str) -> bool:
        # File mentions and quoted text describe the subject, not the request.
        text = re.sub(r"@\S+|`[^`]*`|\"[^\"]*\"", " ", fold(user_prompt))
        text = re.sub(r"[^\w\s]", " ", text)
        text = " ".join(text.split())
        if ENGLISH_START.search(text):
            return True
        if QUESTION.search(text):
            # "Neden çöküyor, düzelt" still ends in an instruction.
            return bool(TURKISH_IMPERATIVE_END.search(text))
        return bool(TURKISH_REQUEST.search(text) or ENGLISH_REQUEST.search(text))


__all__: List[str] = ["IntentCategory", "IntentDecision", "IntentRouter", "fold"]
