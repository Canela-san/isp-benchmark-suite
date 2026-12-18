from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QIcon
from pytestqt.qtbot import QtBot

from ispbench.gui import app as gui_app
from ispbench.gui.main_window import MainWindow
from ispbench.gui.theme import DARK, LIGHT, Tokens, stylesheet

ICON = Path(gui_app.__file__).parent / "resources" / "icon.svg"

pytestmark = pytest.mark.gui


@pytest.mark.parametrize("tokens", [LIGHT, DARK], ids=["light", "dark"])
def test_window_opens_and_shows_the_checks(qtbot: QtBot, tokens: Tokens) -> None:
    window = MainWindow(tokens, QIcon(str(ICON)))
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)
    text = window._checks.text()
    assert "Pasta de dados" in text
    assert "Banco de dados (SQLite)" in text
    assert not window.grab().isNull()


def test_refresh_reflects_new_state(qtbot: QtBot, isolated_data_dir: Path) -> None:
    window = MainWindow(LIGHT, QIcon(str(ICON)))
    qtbot.addWidget(window)
    assert "ainda não há banco" in window._checks.text()
    from ispbench.storage import Database

    Database.open().close()
    window.refresh()
    assert "0 medições" in window._checks.text()


def test_stylesheet_uses_the_tokens() -> None:
    css = stylesheet(DARK)
    assert DARK.background in css
    assert DARK.accent in css


def test_icon_is_a_valid_svg() -> None:
    assert ICON.read_text(encoding="utf-8").lstrip().startswith("<svg")
    assert not QIcon(str(ICON)).isNull()


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert gui_app.main(["--version"]) == 0
    assert "ISP Bench" in capsys.readouterr().out


def test_the_identity_font_loads(qtbot: QtBot) -> None:
    from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF

    from ispbench.gui import fonts

    assert fonts.load() == fonts.FAMILY
    assert {"Regular", "Medium", "SemiBold", "Bold"} <= set(QFontDatabase.styles(fonts.FAMILY))
    widths = []
    for weight in (QFont.Weight.Normal, QFont.Weight.Bold):
        font = QFont(fonts.FAMILY)
        font.setPixelSize(40)
        font.setWeight(weight)
        widths.append(QFontMetricsF(font).horizontalAdvance("ispbench"))
    assert widths[1] > widths[0]  # the weights really are different files
