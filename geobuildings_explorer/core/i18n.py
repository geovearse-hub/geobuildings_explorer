"""Interface language (Arabic or English).

Texts are written in Arabic in the code. ``tr()`` returns the English text when English is selected, and the Arabic
text otherwise (also when a translation is missing, so an untranslated string can never break the interface).
The English catalogue lives in ``i18n_en.py``; ``tests/unit_core.py`` checks that it is complete.
"""
from __future__ import annotations

import re

AR, EN = "ar", "en"
LANGUAGES = (AR, EN)

_lang = AR
_catalogue = None
_ARABIC = re.compile(r"[\u0600-\u06FF]")


def language() -> str:
    return _lang


def set_language(code: str) -> None:
    global _lang
    if code not in LANGUAGES:
        raise ValueError("unknown language: %r" % (code,))
    _lang = code


def is_rtl() -> bool:
    return _lang == AR


def has_arabic(text: str) -> bool:
    return bool(_ARABIC.search(text or ""))


def catalogue() -> dict:
    global _catalogue
    if _catalogue is None:
        from .i18n_en import EN_TEXT
        _catalogue = EN_TEXT
    return _catalogue


def tr(text: str) -> str:
    """English text for an Arabic source text when English is selected; otherwise the text itself."""
    if _lang == AR or not text:
        return text
    return catalogue().get(text, text)
