"""Interface language choice.

The choice (automatic, Arabic or English) is kept in the QGIS profile settings. Automatic follows the language QGIS
itself runs in: Arabic when that is Arabic, English otherwise.
"""
from __future__ import annotations

import logging

from qgis.PyQt.QtCore import QLocale, QSettings

from ..core import i18n

_log = logging.getLogger(__name__)

KEY = "GeoBuildingsExplorer/language"
AUTO = "auto"
CHOICES = (AUTO, i18n.AR, i18n.EN)


def saved_choice() -> str:
    try:
        value = str(QSettings().value(KEY, AUTO))
    except (TypeError, ValueError) as exc:
        _log.debug("language setting unreadable: %s", exc)
        return AUTO
    return value if value in CHOICES else AUTO


def save_choice(choice: str) -> None:
    if choice in CHOICES:
        QSettings().setValue(KEY, choice)


def resolve(choice: str, locale_name: str = "") -> str:
    """'ar' or 'en' for a saved choice; `locale_name` is the QGIS language such as 'ar_EG' (system language if empty)."""
    if choice in (i18n.AR, i18n.EN):
        return choice
    name = (locale_name or QLocale.system().name()).lower()
    return i18n.AR if name.startswith("ar") else i18n.EN


def apply_saved(locale_name: str = "") -> str:
    code = resolve(saved_choice(), locale_name)
    i18n.set_language(code)
    return code
