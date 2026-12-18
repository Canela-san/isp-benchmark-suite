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


LIGHT = Tokens(
    background="#F5F7FA",
    surface="#FFFFFF",
    border="#DDE2EA",
    text="#1C2330",
    text_muted="#5B6576",
    accent="#1B5CF0",
    accent_text="#FFFFFF",
    ok="#009E73",
    info="#0072B2",
    warning="#B26B00",
    error="#C0392B",
)

DARK = Tokens(
    background="#14181F",
    surface="#1D232C",
    border="#2E3642",
    text="#E7EAF0",
    text_muted="#9AA4B5",
    accent="#5B8CFF",
    accent_text="#0B0E13",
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
