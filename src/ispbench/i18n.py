"""Languages of the interface (docs/plano/06-aplicativo.md, 6.8, and docs/adr/0013-traducoes.md).

The source text is Brazilian Portuguese, written in the code. Every other language is a catalog
in ``data/locale/<code>.json`` that maps each Portuguese text to its translation:

- ``tr("Testar agora")`` translates now;
- ``N_("Cabo")`` only marks a text that is translated later, when it is shown (labels kept in
  dictionaries at import time);
- ``trn("{n} medição", "{n} medições", n)`` picks the singular or the plural.

A test reads every ``tr``, ``trn`` and ``N_`` of the code and fails when a text has no
translation, so a new text never reaches the app in Portuguese by accident. A missing entry
falls back to Portuguese instead of breaking anything.
"""

from __future__ import annotations

import json
import locale
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from importlib import resources

SOURCE = "pt_BR"
LANGUAGES = {"pt_BR": "Português (Brasil)", "en": "English"}
"""Code and name of each language, each in its own language."""

_current = SOURCE
_for_now: ContextVar[str | None] = ContextVar("language", default=None)
"""Another one for a moment, only for who asked: a report being made in another thread does not
change the language of the window."""


def N_(text: str) -> str:  # noqa: N802 - the usual name of the gettext marker
    """Mark a text for translation without translating it yet."""
    return text


@cache
def _catalog(code: str) -> dict[str, str]:
    if code == SOURCE:
        return {}
    item = resources.files("ispbench.data").joinpath("locale", f"{code}.json")
    try:
        data = json.loads(item.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {str(k): str(v) for k, v in data.items() if v}


def tr(text: str) -> str:
    """The text in the current language."""
    code = _for_now.get() or _current
    if code == SOURCE:
        return text
    return _catalog(code).get(text, text)


def trn(singular: str, plural: str, n: float) -> str:
    """Singular or plural by ``n``, translated; the caller fills in ``{n}``."""
    return tr(singular if abs(n) == 1 else plural)


def language() -> str:
    return _for_now.get() or _current


def set_language(code: str) -> str:
    """Switch the language; an unknown code falls back to Portuguese. Returns the one in use."""
    global _current
    _current = normalize(code)
    return _current


def normalize(code: str | None) -> str:
    """``pt``, ``pt-BR`` and ``pt_PT.UTF-8`` become ``pt_BR``; ``en_US`` becomes ``en``."""
    value = (code or "").replace("-", "_").split(".")[0].lower()
    if value.startswith("pt"):
        return "pt_BR"
    if value.startswith("en"):
        return "en"
    return SOURCE


def system_language() -> str:
    """The language of the system: Portuguese for Portuguese speakers, English for the rest."""
    for name in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        value = os.environ.get(name, "")
        if value and value not in ("C", "POSIX", "C.UTF-8"):
            return "pt_BR" if value.lower().startswith("pt") else "en"
    try:
        code = locale.getlocale()[0]
    except ValueError:
        code = None
    if not code:
        return SOURCE
    return "pt_BR" if code.lower().startswith(("pt", "portuguese")) else "en"


@contextmanager
def using(code: str) -> Iterator[None]:
    """Another language for a moment (the report is always in Portuguese, for now)."""
    before = _for_now.set(normalize(code))
    try:
        yield
    finally:
        _for_now.reset(before)


__all__ = [
    "LANGUAGES",
    "N_",
    "SOURCE",
    "language",
    "normalize",
    "set_language",
    "system_language",
    "tr",
    "trn",
    "using",
]
