"""Instrument Sans, the identity's font, carried inside the app (src/ispbench/data/fonts)."""

from __future__ import annotations

from importlib import resources

FAMILY = "Instrument Sans"


def load() -> str | None:
    """Register the four weights with Qt and return the family name, or None if Qt refused them
    (the app then keeps the system font)."""
    from PySide6.QtGui import QFontDatabase

    loaded = False
    folder = resources.files("ispbench.data").joinpath("fonts")
    for item in folder.iterdir():
        if item.name.endswith(".ttf"):
            loaded |= QFontDatabase.addApplicationFontFromData(item.read_bytes()) >= 0
    return FAMILY if loaded and FAMILY in QFontDatabase.families() else None
