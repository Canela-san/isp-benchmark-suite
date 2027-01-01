"""Instrument Sans, the identity's font, carried inside the app (src/ispbench/data/fonts)."""

from __future__ import annotations

from importlib import resources

FAMILY = "Instrument Sans"


def load() -> str | None:
    """Register the four weights with Qt and return the family name, or None if Qt refused them
    (the app then keeps the system font)."""
    from PySide6.QtGui import QFontDatabase

    families: set[str] = set()
    folder = resources.files("ispbench.data").joinpath("fonts")
    for item in folder.iterdir():
        if item.name.endswith(".ttf"):
            number = QFontDatabase.addApplicationFontFromData(item.read_bytes())
            # Of this font only: listing every one of the system takes 20 ms at every start.
            families.update(QFontDatabase.applicationFontFamilies(number) if number >= 0 else ())
    return FAMILY if FAMILY in families else None
