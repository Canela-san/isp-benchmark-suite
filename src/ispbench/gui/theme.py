"""Design tokens and the Qt stylesheet built from them (docs/plano/06-aplicativo.md, 6.6).

The colors of the status marks come from the Okabe-Ito palette, which stays distinguishable for
people with color blindness; every mark also has its own symbol, so color is never the only cue.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Tokens:
    background: str
    surface: str
    border: str
    text: str
    text_muted: str
    accent: str
    accent_text: str
    ok: str
    info: str
    warning: str
    error: str


# The identity colors (assets/brand): ink on paper, and the yellow only as a fill with ink on top.
LIGHT = Tokens(
    background="#F6F7F9",
    surface="#FFFFFF",
    border="#E4E7ED",
    text="#18223A",
    text_muted="#4A5468",
    accent="#FFC21A",
    accent_text="#18223A",
    ok="#007A5A",
    info="#0072B2",
    warning="#A85F00",
    error="#C0392B",
)

DARK = Tokens(
    background="#111829",
    surface="#18223A",
    border="#2C3854",
    text="#F6F7F9",
    text_muted="#C9CFDB",
    accent="#FFC21A",
    accent_text="#18223A",
    ok="#33C29A",
    info="#56B4E9",
    warning="#E69F00",
    error="#FF6B5E",
)

RADIUS_PX = 12
SPACING_PX = 16


def stylesheet(t: Tokens) -> str:
    return f"""
    QMainWindow, QWidget#root {{ background: {t.background}; color: {t.text}; }}
    QLabel {{ color: {t.text}; }}
    QLabel[role="title"] {{ font-size: 22pt; font-weight: 700; }}
    QLabel[role="subtitle"] {{ font-size: 11pt; color: {t.text_muted}; }}
    QLabel[role="section"] {{ font-size: 12pt; font-weight: 600; }}
    QLabel[role="muted"] {{ color: {t.text_muted}; }}
    QFrame[role="card"] {{
        background: {t.surface};
        border: 1px solid {t.border};
        border-radius: {RADIUS_PX}px;
    }}
    QPushButton {{
        background: {t.accent};
        color: {t.accent_text};
        border: none;
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 600;
    }}
    QPushButton:hover {{ background: {t.accent}; border: 2px solid {t.text}; }}
    QPushButton:focus {{ border: 2px solid {t.text}; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {t.border}; border-radius: 4px; min-height: 32px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    """
