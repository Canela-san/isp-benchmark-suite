"""Every text on screen can be read, in both themes: measured on the pixels, not on the style
sheet. The open lists are part of it: that is where white text once sat on a white list."""

from __future__ import annotations

from collections import Counter

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QLabel,
    QScrollArea,
    QWidget,
)
from pytestqt.qtbot import QtBot

from ispbench.domain import Scenario
from ispbench.gui import theme
from ispbench.gui.context import AppContext
from ispbench.gui.dns_help import HowToDialog
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.scenario_editor import ScenarioEditor
from ispbench.gui.theme import DARK, LIGHT, Tokens
from tests.gui.conftest import settle

pytestmark = pytest.mark.gui

READABLE = 3.0
"""Below the 4.5:1 of the tokens (tests/unit/test_brand.py): thin strokes are antialiased and
never reach their full color. White on white measures 1."""


def _luminance(pixel: int) -> float:
    channels = [((pixel >> shift) & 0xFF) / 255 for shift in (16, 8, 0)]
    red, green, blue = (
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(image: QImage, area: QRect) -> float:
    """The strongest contrast between the ground (the commonest color) and what is drawn on it."""
    area = area.intersected(image.rect())
    colors = Counter(
        image.pixel(x, y) & 0xFFFFFF
        for y in range(area.top(), area.bottom() + 1)
        for x in range(area.left(), area.right() + 1)
    )
    if not colors:
        return 21.0
    ground = _luminance(colors.most_common(1)[0][0])
    levels = [_luminance(color) for color in colors]
    return max(
        (max(ground, level) + 0.05) / (min(ground, level) + 0.05)
        for level in (min(levels), max(levels))
    )


def _settle(root: QWidget) -> None:
    """Until nothing changes any more: a new size of a part asks for a new layout of what holds it,
    and so on, and what is read in the background (the connection) may come in at any moment."""
    before = None
    for turn in range(30):
        QApplication.processEvents()
        now = [
            (w.size(), w.isVisible(), w.text() if isinstance(w, QLabel) else "")
            for w in root.findChildren(QWidget)
        ]
        if turn >= 3 and now == before:
            return
        before = now


def unreadable(root: QWidget) -> list[str]:
    """Labels and buttons under ``root`` whose text does not stand out, or is cut."""
    _settle(root)
    image = root.grab().toImage()
    scale = image.devicePixelRatio()
    found = []
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, QLabel | QAbstractButton) or not widget.isVisibleTo(root):
            continue
        text = widget.text().strip()
        if not text or not widget.isEnabled() or widget.width() < 4 or _scrolled_away(widget, root):
            continue
        if isinstance(widget, QLabel):
            wraps = widget.wordWrap()
            needs = widget.heightForWidth(widget.width()) if wraps else widget.sizeHint().height()
            if needs > widget.height() + 2:
                found.append(f"{text[:40]!r}: cut, {widget.height()} of {needs} px")
        # A strip across the middle, where the text is even in a tall cell, keeps the test quick.
        corner = widget.mapTo(root, QPoint(0, 0))
        height = min(widget.height(), 40)
        top = corner.y() + (widget.height() - height) // 2
        area = QRect(corner.x(), top, min(widget.width(), 150), height)
        value = contrast(image, QRect(area.topLeft() * scale, area.size() * scale))
        if value < READABLE:
            found.append(f"{text[:40]!r}: {value:.1f}")
    return found


def _scrolled_away(widget: QWidget, root: QWidget) -> bool:
    """Below the fold of a list inside ``root``: not in its image. The list is checked whole."""
    parent = widget.parentWidget()
    while parent is not None and parent is not root:
        area = parent.parentWidget()
        if isinstance(area, QScrollArea) and area.viewport() is parent:
            place = QRect(widget.mapTo(parent, QPoint(0, 0)), widget.size())
            if not parent.rect().contains(place):
                return True
        parent = area
    return False


def unreadable_lists(root: QWidget) -> list[str]:
    """Items of the combo boxes under ``root``, with each list open."""
    found = []
    for combo in root.findChildren(QComboBox):
        if not combo.isVisibleTo(root):
            continue
        combo.showPopup()
        QApplication.processEvents()
        view = combo.view()
        image = view.viewport().grab().toImage()
        for index in range(combo.count()):
            area = view.visualRect(combo.model().index(index, 0))
            value = contrast(image, area.adjusted(0, 0, -max(0, area.width() - 150), 0))
            if value < READABLE:
                found.append(f"{combo.accessibleName()} → {combo.itemText(index)!r}: {value:.1f}")
        combo.hidePopup()
    return found


@pytest.fixture(params=[LIGHT, DARK], ids=["light", "dark"])
def themed(request: pytest.FixtureRequest, qapp: QApplication, ctx: AppContext) -> AppContext:
    tokens: Tokens = request.param
    theme.apply(qapp, tokens)
    request.addfinalizer(lambda: (qapp.setStyleSheet(""), qapp.styleHints().unsetColorScheme()))
    ctx.tokens = tokens
    return ctx


def test_every_text_can_be_read(
    qtbot: QtBot, themed: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    window = MainWindow(themed)
    qtbot.addWidget(window)
    window.resize(window.minimumSize())  # where texts wrap the most
    window.show()
    problems = [f"sidebar: {p}" for p in unreadable_lists(window)]
    for key in ("home", "campaigns", "scenarios", "history", "compare", "lan", "tools", "settings"):
        window.show_screen(key)
        page = settle(window).page if key == "compare" else window.screens[key]
        assert isinstance(page, QScrollArea)
        problems += [f"{key}: {p}" for p in unreadable(page.widget()) + unreadable_lists(page)]
    run = themed.db.runs.select(limit=1)[0]
    for mode in ("result", "diagnosis"):
        window.open_run(run.id, mode)
        problems += [f"{mode}: {p}" for p in unreadable(window.run_page.widget())]
    editor = ScenarioEditor(themed.tokens, window, two_scenarios[1])
    qtbot.addWidget(editor)
    editor.show()
    problems += [f"editor: {p}" for p in unreadable(editor) + unreadable_lists(editor)]
    form = editor.findChild(QScrollArea)
    assert form is not None
    problems += [f"editor's form: {p}" for p in unreadable(form.widget())]
    window.show_wizard(0)
    assert window.wizard is not None
    for step in range(6):
        window.wizard._go(step)
        problems += [f"assistant {step}: {p}" for p in unreadable(window.wizard)]
        problems += [f"assistant {step}: {p}" for p in unreadable_lists(window.wizard)]
    assert not problems


def test_the_dns_notice_and_its_help_can_be_read(
    qtbot: QtBot, themed: AppContext, slow_dns: list[str]
) -> None:
    window = MainWindow(themed)
    qtbot.addWidget(window)
    window.resize(window.minimumSize())
    window.show()
    problems = [f"home: {p}" for p in unreadable(window.home.widget())]
    window.open_run(slow_dns[0], "result")
    problems += [f"result: {p}" for p in unreadable(window.run_page.widget())]
    dialog = HowToDialog(themed.tokens, "Cloudflare", "1.1.1.1", window)
    dialog.show()
    problems += [f"help: {p}" for p in unreadable(dialog)]
    assert not problems


def test_the_measure_sees_white_on_white(qtbot: QtBot) -> None:
    label = QLabel("Novo cenário")
    qtbot.addWidget(label)
    label.setStyleSheet("color: #FFFFFF; background: #FFFFFF;")
    label.show()
    assert unreadable(_holding(label, qtbot))


def _holding(widget: QWidget, qtbot: QtBot) -> QWidget:
    holder = QWidget()
    qtbot.addWidget(holder)
    widget.setParent(holder)
    holder.resize(200, 60)
    widget.resize(160, 30)
    holder.show()
    widget.show()
    return holder
