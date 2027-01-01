"""Design tokens and the Qt stylesheet built from them (docs/plano/06-aplicativo.md, 6.6).

The identity (assets/brand): ink on paper, and the yellow only as a fill with ink on top, never as
text on a light background. The sidebar is always ink, like the banner, in both themes.

Status colors come from the Okabe-Ito palette, which stays distinguishable for people with color
blindness; every mark also has its own symbol and word, so color is never the only cue.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from ispbench.analysis.verdicts import Level


@dataclass(frozen=True, slots=True)
class Tokens:
    dark: bool
    background: str
    surface: str
    surface_alt: str
    """Inputs, table headers and quiet blocks inside a card."""
    border: str
    outline: str
    """Around what the person types in, picks or ticks: stronger than a card's border."""
    text: str
    text_muted: str
    accent: str
    accent_text: str
    accent_soft: str
    ok: str
    info: str
    warning: str
    error: str
    sidebar: str
    sidebar_hover: str
    sidebar_text: str
    sidebar_muted: str
    chart_main: str
    chart_second: str
    chart_grid: str
    selection: str


# Ink #18223A, graphite #4A5468, yellow #FFC21A, pale yellow #FFE7A3, paper #F6F7F9.
LIGHT = Tokens(
    dark=False,
    background="#F6F7F9",
    surface="#FFFFFF",
    surface_alt="#EEF0F4",
    border="#E1E5EC",
    outline="#A3ACBD",
    text="#18223A",
    text_muted="#4A5468",
    accent="#FFC21A",
    accent_text="#18223A",
    accent_soft="#FFF3CF",
    ok="#007A5A",
    info="#0072B2",
    warning="#A85F00",
    error="#C0392B",
    sidebar="#18223A",
    sidebar_hover="#243152",
    sidebar_text="#F6F7F9",
    sidebar_muted="#AEB6C7",
    chart_main="#18223A",
    chart_second="#8A94A8",
    chart_grid="#E6E9EF",
    selection="#FFE7A3",
)

DARK = Tokens(
    dark=True,
    background="#111829",
    surface="#18223A",
    surface_alt="#1F2A45",
    border="#2C3854",
    outline="#55618A",
    text="#F6F7F9",
    text_muted="#C9CFDB",
    accent="#FFC21A",
    accent_text="#18223A",
    accent_soft="#3A3420",
    ok="#33C29A",
    info="#56B4E9",
    warning="#E69F00",
    error="#FF6B5E",
    sidebar="#0C1220",
    sidebar_hover="#1A2440",
    sidebar_text="#F6F7F9",
    sidebar_muted="#9AA4B8",
    chart_main="#FFC21A",
    chart_second="#8A94A8",
    chart_grid="#26324D",
    selection="#4A3F1A",
)

BLACK = replace(
    DARK,
    background="#000000",
    surface="#0D1220",
    surface_alt="#161D30",
    border="#232C44",
    sidebar="#000000",
    sidebar_hover="#161D30",
    chart_grid="#1C2438",
)
"""For screens that turn off what is black (OLED)."""

CONTRAST_DARK = replace(
    DARK,
    background="#000000",
    surface="#000000",
    surface_alt="#141414",
    border="#8C8C8C",
    outline="#FFFFFF",
    text="#FFFFFF",
    text_muted="#E8E8E8",
    accent="#FFD21F",
    accent_text="#000000",
    accent_soft="#332B00",
    ok="#5CF2B8",
    info="#8AD4FF",
    warning="#FFC24D",
    error="#FF9A90",
    sidebar="#000000",
    sidebar_hover="#2B2B2B",
    sidebar_text="#FFFFFF",
    sidebar_muted="#E8E8E8",
    chart_main="#FFD21F",
    chart_second="#D0D0D0",
    chart_grid="#4D4D4D",
    selection="#665500",
)

CONTRAST_LIGHT = replace(
    LIGHT,
    background="#FFFFFF",
    surface="#FFFFFF",
    surface_alt="#F0F0F0",
    border="#595959",
    outline="#000000",
    text="#000000",
    text_muted="#262626",
    accent_text="#000000",
    ok="#00543D",
    info="#004B7A",
    warning="#6B3C00",
    error="#8F1D12",
    sidebar="#000000",
    sidebar_hover="#2B2B2B",
    sidebar_text="#FFFFFF",
    sidebar_muted="#E8E8E8",
    chart_main="#000000",
    chart_second="#595959",
    chart_grid="#C4C4C4",
)

THEMES = {"light": LIGHT, "dark": DARK, "black": BLACK, "contrast_light": CONTRAST_LIGHT,
          "contrast_dark": CONTRAST_DARK}  # fmt: skip

SCENARIO_COLORS = ("#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00")
"""Okabe-Ito, without its yellow (the brand's) and its black (the text's)."""

SPACING_PX = 16
RADIUS_PX = 14
TYPE_SCALE = {"small": 12, "body": 14, "lead": 16, "h3": 20, "h2": 28, "h1": 40}


def level_color(t: Tokens, level: Level | None) -> str:
    if level is None:
        return t.text_muted
    return {
        Level.GREAT: t.ok,
        Level.GOOD: t.ok,
        Level.FAIR: t.warning,
        Level.POOR: t.error,
    }[level]


LEVEL_SYMBOLS = {Level.GREAT: "●", Level.GOOD: "●", Level.FAIR: "◐", Level.POOR: "○"}
"""A shape per level, so the level reads without color."""


def scenario_color(color: str | None, index: int = 0) -> str:
    return color or SCENARIO_COLORS[index % len(SCENARIO_COLORS)]


CHECK_ICON = (Path(__file__).parent / "resources" / "icons" / "check.svg").as_posix()


def palette(t: Tokens) -> QPalette:
    """The colors Qt itself paints with (radio buttons, check boxes, scroll bars, tooltips,
    text selection): without it the dark theme would show light-theme controls."""
    colors = QPalette()
    roles = {
        QPalette.ColorRole.Window: t.background,
        QPalette.ColorRole.WindowText: t.text,
        QPalette.ColorRole.Base: t.surface,
        QPalette.ColorRole.AlternateBase: t.surface_alt,
        QPalette.ColorRole.Text: t.text,
        QPalette.ColorRole.Button: t.surface,
        QPalette.ColorRole.ButtonText: t.text,
        QPalette.ColorRole.BrightText: t.error,
        QPalette.ColorRole.Highlight: t.selection,
        QPalette.ColorRole.HighlightedText: t.text,
        QPalette.ColorRole.ToolTipBase: t.text,
        QPalette.ColorRole.ToolTipText: t.surface,
        QPalette.ColorRole.PlaceholderText: t.text_muted,
        QPalette.ColorRole.Link: t.info,
        QPalette.ColorRole.Light: t.surface,
        QPalette.ColorRole.Midlight: t.surface_alt,
        QPalette.ColorRole.Mid: t.border,
        QPalette.ColorRole.Dark: t.border,
        QPalette.ColorRole.Shadow: t.sidebar,
        QPalette.ColorRole.Accent: t.accent,
    }
    for role, value in roles.items():
        colors.setColor(role, QColor(value))
    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.ButtonText,
    ):
        colors.setColor(QPalette.ColorGroup.Disabled, role, QColor(t.text_muted))
    return colors


_current: list[Tokens] = [LIGHT]


def current() -> Tokens:
    """The theme on screen, for what is not built with a context (the dialogs)."""
    return _current[0]


def system_is_dark(app: QApplication) -> bool:
    """What the desktop uses, whatever this app was told to look like."""
    hints = app.styleHints()
    hints.unsetColorScheme()
    return hints.colorScheme() is Qt.ColorScheme.Dark


def apply(app: QApplication, t: Tokens, *, follow_system: bool = False) -> None:
    """Everything that carries color, together: Qt's own scheme (window frame, native parts), the
    palette and the style sheet. With ``follow_system`` Qt's scheme stays the desktop's, so a
    change there is still announced."""
    _current[0] = t
    hints = app.styleHints()
    if follow_system:
        hints.unsetColorScheme()
    else:
        hints.setColorScheme(Qt.ColorScheme.Dark if t.dark else Qt.ColorScheme.Light)
    app.setPalette(palette(t))
    app.setStyleSheet(stylesheet(t))


def stylesheet(t: Tokens) -> str:
    s = TYPE_SCALE
    return f"""
    * {{ outline: none; }}
    QMainWindow, QWidget#root, QWidget#page, QStackedWidget#pages {{
        background: {t.background};
        color: {t.text};
    }}
    QWidget {{ color: {t.text}; font-size: {s["body"]}px; }}
    QToolTip {{
        background: {t.sidebar};
        color: {t.sidebar_text};
        border: 1px solid {t.sidebar_muted};
        padding: 6px 8px;
    }}

    /* text roles */
    QLabel[role="h1"] {{ font-size: {s["h1"]}px; font-weight: 700; letter-spacing: -0.6px; }}
    QLabel[role="h2"] {{ font-size: {s["h2"]}px; font-weight: 700; letter-spacing: -0.4px; }}
    QLabel[role="h3"] {{ font-size: {s["h3"]}px; font-weight: 600; }}
    QLabel[role="lead"] {{ font-size: {s["lead"]}px; color: {t.text}; }}
    QLabel[role="strong"] {{ font-weight: 600; }}
    QLabel[role="muted"] {{ color: {t.text_muted}; }}
    QLabel[role="small"] {{ font-size: {s["small"]}px; color: {t.text_muted}; }}
    QLabel[role="label"] {{ font-size: {s["small"]}px; font-weight: 600; color: {t.text_muted}; }}
    QLabel[role="value"] {{ font-size: {s["h2"]}px; font-weight: 700; letter-spacing: -0.4px; }}
    QLabel[role="number"] {{ font-size: 20px; font-weight: 700; letter-spacing: -0.3px; }}
    QLabel[role="value-small"] {{ font-size: {s["h3"]}px; font-weight: 600; }}
    QLabel[role="live"] {{ font-size: 64px; font-weight: 700; letter-spacing: -1.5px; }}
    QLabel[role="error"] {{ color: {t.error}; }}
    QLabel[role="pill"] {{
        background: {t.surface_alt};
        border-radius: 9px;
        padding: 3px 10px;
        font-size: {s["small"]}px;
        font-weight: 600;
        color: {t.text_muted};
    }}
    QLabel[role="pill-accent"] {{
        background: {t.accent};
        color: {t.accent_text};
        border-radius: 9px;
        padding: 3px 10px;
        font-size: {s["small"]}px;
        font-weight: 700;
    }}
    QLabel[role="callout"] {{
        background: {t.accent_soft};
        border-radius: 10px;
        padding: 10px 14px;
    }}

    /* surfaces */
    QFrame[role="card"] {{
        background: {t.surface};
        border: 1px solid {t.border};
        border-radius: {RADIUS_PX}px;
    }}
    QFrame[role="quiet"] {{
        background: {t.surface_alt};
        border: none;
        border-radius: 10px;
    }}
    QFrame[role="noticeBar"] {{
        background: {t.accent_soft};
        border: 1px solid {t.accent};
        border-radius: 10px;
    }}
    QFrame[role="hero"] {{
        background: {t.sidebar};
        border: {"1px solid " + t.border if t.dark else "none"};
        border-radius: {RADIUS_PX + 4}px;
    }}
    QFrame[role="hero"] QLabel {{ color: {t.sidebar_text}; }}
    QFrame[role="hero"] QLabel[role="muted"], QFrame[role="hero"] QLabel[role="small"] {{
        color: {t.sidebar_muted};
    }}
    QFrame[role="line"] {{ background: {t.border}; max-height: 1px; border: none; }}

    /* sidebar */
    QFrame#appSidebar {{
        background: {t.sidebar}; border: none;
        border-right: 1px solid {t.border if t.sidebar == t.background else t.sidebar};
    }}
    QFrame#appSidebar QLabel {{ color: {t.sidebar_text}; }}
    QFrame#appSidebar QLabel[role="small"] {{ color: {t.sidebar_muted}; }}
    QToolButton[nav="true"] {{
        background: transparent;
        color: {t.sidebar_text};
        border: none;
        border-radius: 10px;
        padding: 9px 12px;
        text-align: left;
        font-size: {s["body"]}px;
        font-weight: 500;
    }}
    QToolButton[nav="true"]:hover {{ background: {t.sidebar_hover}; }}
    QToolButton[nav="true"]:focus {{ border: 2px solid {t.accent}; }}
    QToolButton[update="true"] {{
        color: {t.accent}; border: 1px solid {t.accent}; font-weight: 600; padding: 8px 11px;
    }}
    QToolButton[nav="true"]:checked {{
        background: {t.accent};
        color: {t.accent_text};
        font-weight: 700;
    }}
    QComboBox[onDark="true"] {{
        background: {t.sidebar_hover};
        color: {t.sidebar_text};
        border: 1px solid {t.sidebar_hover};
        border-radius: 10px;
        padding: 7px 10px;
    }}
    QComboBox[onDark="true"]:hover {{ border-color: {t.sidebar_muted}; }}
    QComboBox[onDark="true"]:focus {{ border: 1px solid {t.accent}; }}

    /* buttons */
    QPushButton {{
        background: {t.surface};
        color: {t.text};
        border: 1px solid {t.border};
        border-radius: 10px;
        padding: 8px 16px;
        font-weight: 600;
    }}
    QPushButton:hover {{ border-color: {t.text_muted}; }}
    QPushButton:focus {{ border: 2px solid {t.text}; }}
    QPushButton:disabled {{ color: {t.text_muted}; background: {t.surface_alt}; }}
    QPushButton[kind="primary"] {{
        background: {t.accent};
        color: {t.accent_text};
        border: 2px solid {t.accent};
    }}
    QPushButton[kind="primary"]:hover {{ border-color: {t.accent_text if not t.dark else t.text}; }}
    QPushButton[kind="primary"]:focus {{ border-color: {t.text}; }}
    QPushButton[kind="primary"]:disabled {{
        background: {t.surface_alt};
        color: {t.text_muted};
        border-color: {t.surface_alt};
    }}
    QPushButton[kind="ghost"] {{ background: transparent; border: 1px solid transparent; }}
    QPushButton[kind="ghost"]:hover {{ background: {t.surface_alt}; }}
    QPushButton[kind="ghost"]:focus {{ border: 2px solid {t.text}; }}
    QToolButton[role="onDark"] {{
        background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 6px;
    color: {t.sidebar_text}; }}
    QToolButton[role="onDark"]:hover {{ background: {t.sidebar_hover}; }}
    QToolButton[role="onDark"]:focus {{ border-color: {t.accent}; }}
    QFrame[role="exampleBar"] {{ background: {t.accent_soft}; border: none; }}
    QPushButton[kind="chip"] {{ padding: 4px 11px; border-radius: 13px; font-weight: 500; }}
    QPushButton[kind="danger"] {{ color: {t.error}; }}
    QPushButton[kind="danger"]:hover {{ border-color: {t.error}; }}
    QPushButton[role="choice"] {{
        background: {t.surface};
        border: 2px solid {t.border};
        border-radius: 12px;
        padding: 0;
        text-align: left;
    }}
    QPushButton[role="choice"]:hover {{ border-color: {t.outline}; }}
    QPushButton[role="choice"]:checked {{ background: {t.accent_soft}; border-color: {t.accent}; }}
    QPushButton[role="choice"]:focus {{ border-color: {t.text}; }}
    QPushButton[role="choice"] QProgressBar {{ background: {t.surface_alt}; max-height: 6px; }}
    QPushButton[role="choice"]:checked QProgressBar {{ background: {t.surface}; }}
    QPushButton#cta {{
        background: {t.accent};
        color: {t.accent_text};
        border: 2px solid {t.accent};
        border-radius: 20px;
        padding: 18px 32px;
        font-size: {s["h3"]}px;
        font-weight: 700;
    }}
    QPushButton#cta:hover {{ border-color: {t.sidebar_text}; }}
    QPushButton#cta:focus {{ border: 3px solid {t.sidebar_text}; }}
    QPushButton#ctaSecondary {{
        background: transparent;
        color: {t.sidebar_text};
        border: 1px solid {t.sidebar_muted};
        border-radius: 14px;
        padding: 10px 18px;
        font-weight: 600;
    }}
    QPushButton#ctaSecondary:hover {{ background: {t.sidebar_hover}; }}
    QPushButton#ctaSecondary:focus {{ border: 2px solid {t.accent}; }}
    QToolButton[role="tool"] {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px;
        padding: 7px 12px; font-weight: 600; color: {t.text};
    }}
    QToolButton[role="tool"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="tool"]:focus {{ border: 2px solid {t.text}; padding: 6px 11px; }}
    QToolButton[role="tool"]:checked {{
        background: {t.accent}; border-color: {t.accent}; color: {t.accent_text};
    }}
    QToolButton[role="tool"]:disabled {{ color: {t.text_muted}; background: transparent; }}
    QFrame[role="segments"] {{
        background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 12px;
    }}
    QToolButton[role="segment"] {{
        background: transparent; border: 2px solid transparent; border-radius: 9px;
        padding: 5px 12px; font-weight: 600; color: {t.text_muted};
    }}
    QToolButton[role="segment"]:hover {{ color: {t.text}; background: {t.surface}; }}
    QToolButton[role="segment"]:focus {{ border-color: {t.text}; }}
    QToolButton[role="segment"]:checked {{ background: {t.accent}; color: {t.accent_text}; }}
    QFrame[role="tabs"] {{ border: none; border-bottom: 1px solid {t.border}; border-radius: 0; }}
    QToolButton[role="tab"] {{
        background: transparent; border: none; border-bottom: 3px solid transparent;
        border-radius: 0; padding: 9px 12px 8px 12px; font-size: 15px; font-weight: 600;
        color: {t.text_muted};
    }}
    QToolButton[role="tab"]:hover {{ color: {t.text}; border-bottom-color: {t.outline}; }}
    QToolButton[role="tab"]:checked {{ color: {t.text}; border-bottom-color: {t.accent}; }}
    QToolButton[role="tab"]:focus {{ background: {t.surface_alt}; }}
    QToolButton[role="pick"] {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 15px;
        padding: 6px 10px 6px 12px; font-weight: 600;
    }}
    QToolButton[role="pick"]:hover {{ border-color: {t.outline}; }}
    QToolButton[role="pick"]:focus {{ border: 2px solid {t.text}; padding: 5px 9px 5px 11px; }}
    QFrame[role="switch"] {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 15px;
    }}
    QFrame[role="switch"][on="true"] {{ border-color: {t.outline}; }}
    QFrame[role="switch"][on="false"] {{ background: transparent; border-style: dashed; }}
    QFrame[role="switch"]:hover {{ border-color: {t.text_muted}; }}
    QPushButton[role="leader"] {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; padding: 0;
        text-align: left;
    }}
    QPushButton[role="leader"]:hover {{ border-color: {t.outline}; }}
    QPushButton[role="leader"]:focus {{ border: 2px solid {t.text}; }}
    QFrame[role="toast"] {{
        background: {t.sidebar}; border: 1px solid {t.sidebar_muted}; border-radius: 12px;
    }}
    QFrame[role="toast"] QLabel {{ color: {t.sidebar_text}; }}
    QPushButton[kind="toast"] {{
        background: transparent; color: {t.accent}; border: 2px solid transparent;
        padding: 4px 10px;
    }}
    QPushButton[kind="toast"]:hover {{ background: {t.sidebar_hover}; }}
    QPushButton[kind="toast"]:focus {{ border-color: {t.accent}; }}
    QFrame[role="cardTarget"] {{
        background: {t.accent_soft}; border: 2px solid {t.accent}; border-radius: {RADIUS_PX}px;
    }}
    QPushButton[kind="title"] {{
        background: transparent; border: 2px solid transparent; border-radius: 12px;
        padding: 2px 36px 2px 8px; margin-left: -10px; text-align: left;
        font-size: {s["h2"]}px; font-weight: 700; letter-spacing: -0.4px;
    }}
    QPushButton[kind="title"]:hover {{ background: {t.surface_alt}; }}
    QPushButton[kind="title"]:focus {{ border-color: {t.text}; }}
    QFrame[role="chip"] {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 15px;
    }}
    QFrame[role="chip"]:hover {{ border-color: {t.outline}; }}
    QToolButton[role="chipName"], QToolButton[role="chipCross"] {{
        background: transparent; border: 2px solid transparent; border-radius: 13px;
    }}
    QToolButton[role="chipName"] {{ padding: 4px 6px; font-weight: 600; }}
    QToolButton[role="chipName"][faded="true"] {{ color: {t.text_muted}; font-weight: 500; }}
    QToolButton[role="chipCross"] {{ padding: 4px; }}
    QToolButton[role="chipCross"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="chipName"]:focus, QToolButton[role="chipCross"]:focus {{
        border-color: {t.text};
    }}
    QToolButton[role="chipAdd"] {{
        background: transparent; border: 1px dashed {t.outline}; border-radius: 15px;
        padding: 6px 12px; font-weight: 600; color: {t.text_muted};
    }}
    QToolButton[role="chipAdd"]:hover {{ color: {t.text}; border-color: {t.text_muted}; }}
    QToolButton[role="chipAdd"]:focus {{ border: 2px solid {t.text}; padding: 5px 11px; }}
    QFrame[role="popup"] {{
        background: {t.surface}; border: 1px solid {t.outline}; border-radius: 0;
    }}
    QListWidget[role="choices"] {{ border: none; border-radius: 0; background: {t.surface}; }}
    QListWidget[role="choices"]::item {{ padding: 5px 8px; border-radius: 7px; }}
    QListWidget[role="choices"]::item:hover, QListWidget[role="choices"]::item:selected {{
        background: {t.selection}; color: {t.text};
    }}
    QListWidget[role="choices"]::item:disabled {{ background: transparent; }}
    QListWidget[role="choices"]::indicator {{
        width: 14px; height: 14px; border-radius: 5px;
        border: 2px solid {t.text_muted}; background: {t.surface};
    }}
    QListWidget[role="choices"]::indicator:checked {{
        border-color: {t.accent}; background: {t.accent}; image: url("{CHECK_ICON}");
    }}
    QFrame[role="drawer"] {{ background: {t.surface}; border-left: 1px solid {t.border}; }}
    QToolButton[role="dots"] {{
        background: transparent; border: 2px solid transparent; border-radius: 9px; padding: 3px;
    }}
    QToolButton[role="dots"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="dots"]:focus {{ border-color: {t.text}; }}
    QToolButton[role="dots"]::menu-indicator {{ image: none; }}
    QFrame[role="hero"] QToolButton[role="dots"]:hover {{ background: {t.sidebar_hover}; }}
    QFrame[role="hero"] QToolButton[role="dots"]:focus {{ border-color: {t.sidebar_text}; }}
    /* the plan and the map */
    QFrame#planBar {{ background: {t.surface}; border: none; border-bottom: 1px solid {t.border}; }}
    QFrame#planStatus {{ background: {t.surface}; border: none; border-top: 1px solid {t.border}; }}
    QFrame#toolStrip {{ background: {t.surface}; border: none;
        border-right: 1px solid {t.border}; }}
    QFrame#toolStrip QToolButton {{ border: none; padding: 0; background: transparent; }}
    QFrame#toolStrip QToolButton:hover {{ background: {t.surface_alt}; }}
    QFrame#toolStrip QToolButton:focus {{ border: 2px solid {t.text}; padding: 0; }}
    QFrame#toolStrip QToolButton:checked {{ background: {t.accent}; }}
    QScrollArea#planPanel {{ background: {t.surface}; border: none;
        border-left: 1px solid {t.border}; }}
    QWidget#planPanelBody {{ background: {t.surface}; }}
    QFrame#planNotice {{ background: {t.selection}; border: none; }}
    QFrame[role="standing"] {{ background: {t.surface_alt}; border: none; border-radius: 14px; }}
    QToolButton[role="homeName"] {{
        background: transparent; border: 2px solid transparent; border-radius: 9px;
        padding: 4px 6px; font-size: 17px; font-weight: 700; color: {t.text}; text-align: left;
    }}
    QToolButton[role="homeName"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="homeName"]:focus {{ border-color: {t.text}; }}
    QToolButton[role="floorTab"], QToolButton[role="toggle"] {{
        background: transparent; border: 2px solid transparent; border-radius: 9px;
        padding: 4px 10px; font-weight: 600; color: {t.text_muted};
    }}
    QToolButton[role="floorTab"]:hover, QToolButton[role="toggle"]:hover {{
        background: {t.surface_alt}; color: {t.text};
    }}
    QToolButton[role="floorTab"]:focus, QToolButton[role="toggle"]:focus {{
        border-color: {t.text};
    }}
    QToolButton[role="floorTab"]:checked, QToolButton[role="toggle"]:checked {{
        background: {t.selection}; color: {t.text};
    }}
    QToolButton[role="square"] {{
        background: transparent; border: 2px solid transparent; border-radius: 9px; padding: 5px;
    }}
    QToolButton[role="square"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="square"]:focus {{ border-color: {t.text}; }}
    QToolButton[role="square"]:checked {{ background: {t.accent}; }}
    QToolButton[role="piece"] {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px;
    }}
    QToolButton[role="piece"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="piece"]:focus {{ border: 2px solid {t.text}; }}
    QToolButton[role="piece"]:checked {{
        background: {t.accent}; border-color: {t.accent}; color: {t.accent_text};
    }}
    QToolButton[role="bare"] {{
        background: transparent; border: 2px solid transparent; border-radius: 8px;
    }}
    QToolButton[role="bare"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="bare"]:focus {{ border-color: {t.text}; }}
    QFrame[role="entry"] {{
        background: {t.surface}; border: 1px solid {t.outline}; border-radius: 12px;
    }}
    QFrame[role="entry"] QLineEdit {{ font-weight: 600; }}
    QLineEdit[strong="true"] {{ font-size: 19px; font-weight: 700; }}
    QLineEdit[wrong="true"], QLineEdit[wrong="true"]:focus {{ border: 2px solid {t.error};
        padding: 6px 9px; }}
    QToolButton[role="fold"] {{
        background: transparent; border: 2px solid transparent; border-radius: 9px;
        padding: 7px 6px; font-weight: 500; color: {t.text}; text-align: left;
    }}
    QToolButton[role="fold"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="fold"]:focus {{ border-color: {t.text}; }}
    QToolButton[role="help"] {{
        background: transparent;
        border: none;
        border-radius: 9px;
        padding: 1px;
    }}
    QToolButton[role="help"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="help"]:focus {{ border: 2px solid {t.text}; }}
    QToolButton[role="device"] {{
        background: transparent; border: 2px solid transparent; border-radius: 10px;
        padding: 7px 8px; font-weight: 600; color: {t.text}; text-align: left;
    }}
    QToolButton[role="device"]:hover {{ background: {t.surface_alt}; }}
    QToolButton[role="device"]:focus {{ border-color: {t.text}; }}
    QToolButton[role="device"]:checked {{ background: {t.selection}; }}
    QToolButton[role="link"] {{
        background: transparent;
        border: none;
        color: {t.info};
        font-weight: 600;
        padding: 0;
    }}
    QToolButton[role="link"]:focus {{ border-bottom: 2px solid {t.text}; }}

    /* inputs */
    QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox, QSpinBox, QDateTimeEdit {{
        background: {t.surface};
        color: {t.text};
        border: 1px solid {t.outline};
        border-radius: 8px;
        padding: 7px 10px;
        selection-background-color: {t.selection};
        selection-color: {t.text};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDoubleSpinBox:focus,
    QSpinBox:focus, QDateTimeEdit:focus {{
        border: 2px solid {t.text};
        padding: 6px 9px;
    }}
    QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QDoubleSpinBox:disabled {{
        color: {t.text_muted}; background: {t.surface_alt};
    }}
    /* The open list: Qt's menu-like popup ignores these colors, the list one follows them. */
    QComboBox {{ combobox-popup: 0; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: none; }}
    QComboBox QAbstractItemView {{
        background: {t.surface};
        color: {t.text};
        border: 1px solid {t.outline};
        border-radius: 0;
        padding: 4px;
        outline: none;
    }}
    QComboBox QAbstractItemView::item {{
        color: {t.text};
        padding: 7px 8px;
        border-radius: 6px;
    }}
    QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {{
        background: {t.selection};
        color: {t.text};
    }}
    QDateTimeEdit::drop-down {{ border: none; width: 30px; }}
    QDateTimeEdit::down-arrow {{ image: none; }}
    QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {t.surface}; }}
    QCalendarWidget QToolButton {{
        background: transparent; color: {t.text}; border: none; border-radius: 8px;
        font-weight: 600; padding: 6px 8px;
    }}
    QCalendarWidget QToolButton:hover {{ background: {t.surface_alt}; }}
    QCalendarWidget QToolButton::menu-indicator {{ image: none; }}
    QCalendarWidget QAbstractItemView {{
        background: {t.surface}; color: {t.text}; border: none; outline: none;
        selection-background-color: {t.accent}; selection-color: {t.accent_text};
    }}
    QCalendarWidget QAbstractItemView:disabled {{ color: {t.text_muted}; }}
    QRadioButton, QCheckBox {{ spacing: 8px; }}
    QRadioButton::indicator {{
        width: 12px; height: 12px; border-radius: 8px;
        border: 2px solid {t.text_muted}; background: {t.surface};
    }}
    QRadioButton::indicator:checked {{
        width: 6px; height: 6px; border: 5px solid {t.accent}; background: {t.accent_text};
    }}
    QRadioButton::indicator:disabled {{ border-color: {t.border}; }}
    QRadioButton:disabled, QCheckBox:disabled {{ color: {t.text_muted}; }}
    QCheckBox::indicator {{
        width: 14px; height: 14px; border-radius: 5px;
        border: 2px solid {t.text_muted}; background: {t.surface};
    }}
    QCheckBox::indicator:checked {{
        border-color: {t.accent}; background: {t.accent}; image: url("{CHECK_ICON}");
    }}
    QCheckBox::indicator:disabled {{ border-color: {t.border}; background: {t.surface_alt}; }}
    QRadioButton:focus, QCheckBox:focus {{ color: {t.text}; font-weight: 600; }}

    /* tables */
    QTableView, QTreeView, QListView {{
        background: {t.surface};
        alternate-background-color: {t.surface_alt};
        border: 1px solid {t.border};
        border-radius: 10px;
        gridline-color: transparent;
        selection-background-color: {t.selection};
        selection-color: {t.text};
    }}
    QTableView:focus {{ border: 2px solid {t.text}; }}
    QHeaderView::section {{
        background: {t.surface_alt};
        color: {t.text_muted};
        border: none;
        padding: 8px 10px;
        font-weight: 600;
        font-size: {s["small"]}px;
    }}
    QTableView::item {{ padding: 6px 10px; border: none; }}

    /* progress */
    QProgressBar {{
        background: {t.sidebar_hover};
        border: none;
        border-radius: 4px;
        max-height: 8px;
        min-height: 8px;
        text-align: center;
        color: transparent;
    }}
    QProgressBar::chunk {{ background: {t.accent}; border-radius: 4px; }}
    QFrame[role="card"] QProgressBar {{ background: {t.surface_alt}; }}
    QFrame[role="noticeBar"] QProgressBar {{
        background: {t.surface}; min-height: 6px; max-height: 6px; border-radius: 3px;
    }}
    QFrame[role="noticeBar"] QProgressBar::chunk {{ border-radius: 3px; }}

    /* scrolling */
    QScrollArea {{ border: none; background: transparent; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {t.border}; border-radius: 4px; min-height: 32px; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{
        background: {t.border};
        border-radius: 4px;
        min-width: 32px;
    }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QMenu {{
        background: {t.surface};
        color: {t.text};
        border: 1px solid {t.border};
        border-radius: 8px;
        padding: 4px;
    }}
    QMenu::item {{ padding: 6px 16px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {t.selection}; color: {t.text}; }}
    QDialog {{ background: {t.background}; }}
    """
