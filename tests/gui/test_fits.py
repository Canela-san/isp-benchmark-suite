"""No window cuts or squeezes its words: each one of the app, in a screen with room and in a small
one, in both languages. What does not fit scrolls, and the buttons stay in sight."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QRadioButton,
    QScrollArea,
    QToolButton,
    QWidget,
)

from ispbench import i18n
from ispbench.analysis.cleanup import Suspect
from ispbench.domain import Scenario
from ispbench.exchange import whole
from ispbench.gui import dialogs, fonts, theme, widgets
from ispbench.gui.context import AppContext
from ispbench.gui.dns_help import HowToDialog
from ispbench.gui.events import EventDialog, EventsDialog
from ispbench.gui.help import HelpDialog
from ispbench.gui.isps.complain import ContactDialog
from ispbench.gui.isps.marks import PriceDialog
from ispbench.gui.library import MoveDialog
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.analysis_dialogs import AssembleDialog, PanelsDialog, SideDialog
from ispbench.gui.pages.backup import BackupDialog
from ispbench.gui.pages.campaign_editor import CampaignEditor
from ispbench.gui.pages.cleanup_dialog import CleanupDialog
from ispbench.gui.pages.copies_dialog import CopiesDialog
from ispbench.gui.pages.scenario_editor import ScenarioEditor
from ispbench.gui.plan.air_view import AirDialog
from ispbench.gui.plan.draft import Draft
from ispbench.gui.plan.model_view import ModelDialog
from ispbench.gui.plan.walls_table import WallsDialog
from ispbench.gui.rooms import RoomDialog
from ispbench.gui.update_notice import UpdateDialog
from tests.gui.conftest import no_loose_windows, settle
from tests.homes import draw_home

pytestmark = pytest.mark.gui

SMALL = QRect(0, 0, 1024, 560)
"""What is left of a notebook of 1366x768 with everything at 125%."""
LONG = (
    "Por aqui passa uma explicação comprida, que ocupa várias linhas e não pode ser cortada. " * 4
)


def cut(root: QWidget) -> list[str]:
    """What is shorter or narrower than its words, and what sits out of the window."""
    found = []
    for widget in root.findChildren(QWidget):
        if not widget.isVisibleTo(root) or widget.width() < 4:
            continue
        name = _name(widget)
        if isinstance(widget, QLabel):
            if not widget.text() or isinstance(widget, widgets.PathLabel):  # that one shortens
                continue
            wraps = widget.wordWrap()
            need = widget.heightForWidth(widget.width()) if wraps else widget.sizeHint().height()
            if widget.height() + 1 < need:
                found.append(f"{name}: {widget.height()} of {need} px of height")
            if not wraps and widget.width() + 1 < widget.sizeHint().width():
                found.append(f"{name}: {widget.width()} of {widget.sizeHint().width()} px of width")
        elif isinstance(widget, QComboBox | QLineEdit | QAbstractSpinBox | QAbstractButton):
            hint = widget.sizeHint()
            if isinstance(widget, QAbstractButton) and (
                widget.property("nav") or not _written(widget)
            ):
                # The menu and the pictures have air to give before anything is cut.
                least = max(widget.fontMetrics().height() + 8, widget.iconSize().height())
                hint.setHeight(min(hint.height(), least if _written(widget) else least - 8))
            if isinstance(widget.parentWidget(), QComboBox | QAbstractSpinBox):
                continue  # a part of the field
            if widget.maximumHeight() > hint.height() and widget.height() + 1 < hint.height():
                found.append(f"{name}: {widget.height()} of {hint.height()} px of height")
            words = isinstance(widget, QCheckBox | QRadioButton) or (
                isinstance(widget, QAbstractButton) and bool(widget.text())
                and not (isinstance(widget, QToolButton)
                         and widget.toolButtonStyle() is Qt.ToolButtonStyle.ToolButtonIconOnly)
            )  # fmt: skip
            if words and widget.width() + 1 < widget.minimumSizeHint().width():
                found.append(f"{name}: {widget.width()} of {hint.width()} px of width")
            if isinstance(widget, QComboBox) and not isinstance(widget, widgets.NameCombo):
                room = widget.width() - 44  # the sides and the arrow
                asks = widget.fontMetrics().horizontalAdvance(widget.currentText())
                if room < asks:
                    found.append(f"{name}: {room} of {asks} px for the choice")
        else:
            continue
        place = QRect(widget.mapTo(root, QPoint(0, 0)), widget.size())
        if place.right() > root.width() + 1 or place.left() < -1:
            found.append(f"{name}: out of the window, from {place.left()} to {place.right()}")
    return found


def _written(button: QAbstractButton) -> bool:
    only = Qt.ToolButtonStyle.ToolButtonIconOnly
    return bool(button.text()) and not (
        isinstance(button, QToolButton) and button.toolButtonStyle() is only
    )


def _name(widget: QWidget) -> str:
    text = widget.property("text") or widget.accessibleName() or ""
    return f"{type(widget).__name__} {str(text)[:44]!r}"


def _foot_in_sight(root: QDialog) -> list[str]:
    """Buttons that are not inside something that scrolls must be on the screen."""
    found = []
    for button in root.findChildren(QAbstractButton):
        parent, scrolls = button.parentWidget(), False
        while parent is not None and parent is not root:
            scrolls |= isinstance(parent, QScrollArea)
            parent = parent.parentWidget()
        if button.isVisibleTo(root) and not scrolls and button.text():
            low = button.mapTo(root, QPoint(0, button.height())).y()
            if low > root.height():
                found.append(f"{_name(button)}: below the window")
    return found


@pytest.fixture(params=["pt_BR", "en"])
def spoken(request: pytest.FixtureRequest) -> Iterator[str]:
    with i18n.using(request.param):
        yield request.param


@pytest.fixture(params=["roomy", "small"])
def screen(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    if request.param == "small":
        fake = SimpleNamespace(availableGeometry=lambda: SMALL)
        monkeypatch.setattr(QDialog, "screen", lambda _: fake)
    return str(request.param)


@pytest.fixture
def styled(ctx: AppContext) -> Iterator[AppContext]:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = app.font()
    app.setFont(fonts.load() or before)
    theme.apply(app, ctx.tokens)
    yield ctx
    app.setStyleSheet("")
    app.setFont(before)
    app.styleHints().unsetColorScheme()


def _every_dialog(
    ctx: AppContext, window: MainWindow, scenario: Scenario, folder: Path
) -> dict[type[QDialog], Callable[[], QDialog]]:
    saved = whole.save(ctx.db, folder / "tudo.ispbackup")
    suspect = Suspect("vpn", "VPN ligada", LONG, tuple(r.id for r in ctx.db.runs.select(limit=2)))
    home = draw_home()
    now = settle(window).answer
    assert now is not None

    def backup() -> QDialog:
        with whole.open_backup(saved.path) as opened:
            return BackupDialog(window, opened, opened.inside)

    return {
        CampaignEditor: lambda: CampaignEditor(ctx, window, "half-hour"),
        ScenarioEditor: lambda: ScenarioEditor(ctx.tokens, window, scenario),
        EventDialog: lambda: EventDialog(ctx, window),
        EventsDialog: lambda: EventsDialog(ctx, window),
        MoveDialog: lambda: MoveDialog(ctx, window, 3, scenario),
        CleanupDialog: lambda: CleanupDialog(window, [suspect] * 5),
        BackupDialog: backup,
        RoomDialog: lambda: RoomDialog(window, "Onde?", ["Sala", "Quarto"], can_clear=True),
        PriceDialog: lambda: PriceDialog(ctx, window, scenario),
        ContactDialog: lambda: ContactDialog(ctx, window, scenario.id),
        HowToDialog: lambda: HowToDialog(ctx.tokens, "Cloudflare", "1.1.1.1", window),
        CopiesDialog: lambda: CopiesDialog(ctx, window),
        HelpDialog: lambda: HelpDialog(window, ctx.tokens),
        AirDialog: lambda: AirDialog(ctx, window),
        WallsDialog: lambda: WallsDialog(window, Draft(home)),
        ModelDialog: lambda: ModelDialog(home, home.floors[0].id, None, ctx.tokens, window),
        SideDialog: lambda: SideDialog(ctx, window, now.table, None),
        PanelsDialog: lambda: PanelsDialog(ctx, window),
        AssembleDialog: lambda: AssembleDialog(ctx, window, now),
        UpdateDialog: lambda: UpdateDialog(ctx, window, "9.9.9", lambda: None),
        dialogs.TableDialog: lambda: dialogs.TableDialog("Uma tabela", ["A", "B"], [], window),
    }


def test_every_window_shows_all_its_words(
    styled: AppContext, window: MainWindow, two_scenarios: tuple[Scenario, Scenario],
    tmp_path: Path, screen: str, spoken: str, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setattr(AirDialog, "look", lambda _: None)
    window.show_screen("compare")
    settle(window)
    made = _every_dialog(styled, window, two_scenarios[1], tmp_path)
    problems = []
    for kind, make in made.items():
        with no_loose_windows():
            dialog = make()
            dialog.show()
            for _ in range(4):
                QApplication.processEvents()
        name = kind.__name__
        problems += [f"{name}: {p}" for p in cut(dialog) + _foot_in_sight(dialog)]
        if screen == "small" and dialog.height() > SMALL.height():
            problems.append(f"{name}: {dialog.height()} px, taller than the screen")
        dialog.close()
        dialog.deleteLater()
    assert not problems, "\n".join(problems)


def test_no_window_was_forgotten(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario], tmp_path: Path
) -> None:
    window.show_screen("compare")
    known = set(_every_dialog(ctx, window, two_scenarios[0], tmp_path)) | {widgets.Sheet}

    def below(kind: type[QDialog]) -> Iterator[type[QDialog]]:
        for each in kind.__subclasses__():
            yield each
            yield from below(each)

    ours = {k for k in below(QDialog) if k.__module__.startswith("ispbench.")}
    assert ours <= known, ours - known


QUESTIONS: dict[str, Callable[[QWidget], object]] = {
    "ask": lambda w: dialogs.ask(w, "Uma pergunta?", LONG * 2, [("Sim", "primary"), ("Não", None)]),
    "ask_text": lambda w: dialogs.ask_text(w, "Um nome", LONG, "", "Guardar"),
    "ask_when": lambda w: dialogs.ask_when(w, "Quando?", LONG, "Guardar"),
    "typed": lambda w: dialogs.confirm_typed(w, "Apagar?", LONG * 2, "apagar", "Apagar tudo"),
    "lines": lambda w: dialogs.edit_lines(w, "Uma lista", LONG, ["a", "b"], ["a"], lambda _: LONG),
    "note": lambda w: PanelsDialog.name_and_note(w, "Um painel", LONG),
}


@pytest.mark.parametrize("which", list(QUESTIONS))
def test_every_question_shows_all_its_words(
    styled: AppContext, window: MainWindow, screen: str, which: str
) -> None:
    found: list[str] = []

    def look() -> None:
        dialog = next(w for w in QApplication.topLevelWidgets()
                      if isinstance(w, QDialog) and w.isVisible())  # fmt: skip
        for _ in range(4):
            QApplication.processEvents()
        found.extend(cut(dialog) + _foot_in_sight(dialog))
        if screen == "small" and dialog.height() > SMALL.height():
            found.append(f"{dialog.height()} px, taller than the screen")
        dialog.reject()

    QTimer.singleShot(0, look)
    QUESTIONS[which](window)
    assert not found, "\n".join(found)


def test_the_fields_of_a_campaign_are_never_squeezed(
    styled: AppContext, window: MainWindow, two_scenarios: tuple[Scenario, Scenario], screen: str
) -> None:
    """What the person saw: the letters cut in half, on a screen shorter than the window."""
    dialog = CampaignEditor(styled, window, "week")
    dialog.show()
    QApplication.processEvents()
    dialog.resize(dialog.width(), 380)  # and whoever makes it smaller by hand
    dialog.times.setText("a cada hora")
    for _ in range(4):
        QApplication.processEvents()
    assert not cut(dialog), cut(dialog)
    assert dialog.area.verticalScrollBar().maximum() > 0
    dialog.close()


def test_every_screen_shows_all_its_words(
    styled: AppContext, two_scenarios: tuple[Scenario, Scenario], spoken: str
) -> None:
    other = MainWindow(styled)
    other.resize(other.minimumSize())
    other.show()
    problems = []
    for key in other.nav_buttons:
        other.show_screen(key)
        if key == "compare":
            settle(other)
        if key == "isps":  # its numbers come from another thread
            assert other.isps.away.wait()
        for _ in range(5):
            QApplication.processEvents()
        problems += [f"{key}: {p}" for p in cut(other)]
    other.shut_down()
    other.deleteLater()
    assert not problems, "\n".join(dict.fromkeys(problems))
