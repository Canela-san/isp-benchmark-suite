"""The help inside the app: the questions of the screen first, found by any word."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QLabel
from pytestqt.qtbot import QtBot

from ispbench import i18n
from ispbench.gui import help as help_module
from ispbench.gui import widgets
from ispbench.gui.help import QUESTIONS, HelpDialog, _Fold, look_up
from ispbench.gui.main_window import NAV, MainWindow
from tests.gui.test_accessibility import unnamed

pytestmark = pytest.mark.gui


def folds(dialog: HelpDialog) -> list[_Fold]:
    QApplication.processEvents()
    return [f for f in dialog.findChildren(_Fold) if f.isVisibleTo(dialog)]


def test_f1_opens_with_the_questions_of_the_screen(qtbot: QtBot, window: MainWindow) -> None:
    window.show_screen("campaigns")
    qtbot.keySequence(window, QKeySequence("F1"))
    dialog = window._help
    assert dialog is not None and dialog.isVisible() and not dialog.isModal()
    first = folds(dialog)[0]
    assert "campanha" in first.head.text() or "medição" in first.head.text()
    assert not first.answer.isVisibleTo(dialog)
    first.head.click()
    assert first.answer.isVisibleTo(dialog)
    assert first.head.accessibleDescription() == first.answer.text()
    window.show_screen("map")
    again = window.open_help()
    assert again is dialog and "desenho" in folds(dialog)[0].head.text()
    assert not unnamed(dialog)
    dialog.close()


def test_every_screen_of_the_menu_has_an_answer() -> None:
    answered = {screen for q in QUESTIONS for screen in q.screens}
    missing = {key for key, _, _ in NAV} - answered - {"tools"}  # each tool explains itself
    assert not missing


@pytest.mark.parametrize(
    ("text", "asked"),
    [("jitter", "jitter"), ("BACKUP", "backup"), ("excluir", "saiu errada"), ("culpa", "de quem")],
)
def test_it_is_found_by_any_word(text: str, asked: str) -> None:
    assert asked in look_up(text)[0][0].lower()


def test_nothing_found_says_so(window: MainWindow) -> None:
    dialog = window.open_help()
    assert dialog is not None
    dialog.search.setText("xyzxyz")
    assert not folds(dialog)
    assert any("Nada com essas palavras" in w.text() for w in dialog.findChildren(QLabel))
    dialog.search.setText("roteador")
    assert len(folds(dialog)) > 2 and folds(dialog)[0].answer.isVisibleTo(dialog)
    dialog.close()


def test_ctrl_k_knows_the_questions(window: MainWindow) -> None:
    place = next(p for p in window._many_places() if p.name == "Como faço um backup de tudo?")
    place.go()
    assert window._help is not None and folds(window._help)[0].answer.isVisibleTo(window._help)
    window._help.close()


def test_the_help_is_in_english_too(window: MainWindow) -> None:
    with i18n.using("en"):
        assert look_up("backup")[0][0].startswith("How do I")
        dialog = HelpDialog(window, window.ctx.tokens, "map")
        assert "draw" in folds(dialog)[0].head.text()
        dialog.close()


def test_a_screen_reader_hears_the_notices(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []

    class Reader:
        @staticmethod
        def isActive() -> bool:  # noqa: N802 - Qt
            return True

        @staticmethod
        def updateAccessibility(event: object) -> None:  # noqa: N802 - Qt
            said.append(event.message())  # type: ignore[attr-defined]

    monkeypatch.setattr(widgets, "QAccessible", Reader)
    window.ctx.say("Guardado")
    assert said == ["Guardado"]
    assert help_module.METHOD.startswith("https://")
