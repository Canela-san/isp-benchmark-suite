"""The brand files: present, self-contained and in the identity colors."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ispbench.gui.theme import DARK, LIGHT, Tokens

ROOT = Path(__file__).resolve().parents[2]
BRAND = ROOT / "assets" / "brand"
FONTS = ROOT / "src" / "ispbench" / "data" / "fonts"


@pytest.mark.parametrize("name", ["logo.svg", "logo-dark.svg", "banner.svg", "social-preview.svg"])
def test_svgs_draw_the_text_as_outlines(name: str) -> None:
    svg = (BRAND / name).read_text(encoding="utf-8")
    assert "<text" not in svg  # the same with or without the font installed
    assert not re.search(r"(href|src)\s*=", svg)  # nothing loaded from elsewhere
    assert "#FFC21A" in svg and "#18223A" in svg


def test_social_preview_has_githubs_size() -> None:
    data = (BRAND / "social-preview.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    assert (width, height) == (1280, 640)
    assert len(data) < 1024 * 1024  # GitHub's limit


def test_fonts_travel_with_their_license() -> None:
    names = {p.name for p in FONTS.iterdir()}
    assert {
        "instrument-sans.woff2",
        "InstrumentSans-Regular.ttf",
        "InstrumentSans-Medium.ttf",
        "InstrumentSans-SemiBold.ttf",
        "InstrumentSans-Bold.ttf",
        "OFL.txt",
    } <= names
    assert "SIL Open Font License" in (FONTS / "OFL.txt").read_text(encoding="utf-8")
    assert (FONTS / "instrument-sans.woff2").read_bytes()[:4] == b"wOF2"


def _luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("tokens", [LIGHT, DARK], ids=["light", "dark"])
def test_theme_text_is_readable(tokens: Tokens) -> None:
    """WCAG AA (4.5:1) for text, on the page and on the cards; the yellow only behind ink."""
    for ground in (tokens.background, tokens.surface):
        for ink in (
            tokens.text,
            tokens.text_muted,
            tokens.ok,
            tokens.info,
            tokens.warning,
            tokens.error,
        ):
            assert _contrast(ink, ground) >= 4.5, (ink, ground)
    assert _contrast(tokens.accent_text, tokens.accent) >= 4.5
