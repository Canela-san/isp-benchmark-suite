"""The app the way each one likes it: sizes, themes, the menu, the home screen, the search of the
settings, the icon near the clock, the phone and the news."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QInputDialog,
    QLabel,
    QWidget,
)
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench import phone, updates
from ispbench.campaigns import courtesy
from ispbench.config import Config
from ispbench.domain import Scenario
from ispbench.gui import app as app_module
from ispbench.gui import dialogs, news, theme
from ispbench.gui import tray as tray_module
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import NARROW_WIDTH, SIDE_WIDTH, MainWindow
from ispbench.gui.pages.cleanup_dialog import CleanupDialog
from ispbench.gui.pages.home import PARTS
from ispbench.gui.pages.settings import SECTIONS, THEMES
from ispbench.gui.update_notice import UpdateDialog


def said(widget: QWidget) -> str:
    QApplication.processEvents()
    return " ".join(w.text() for w in widget.findChildren(QLabel) if w.isVisibleTo(widget))


def written(widget: QWidget, text: str) -> list[QAbstractButton]:
    return [b for b in widget.findChildren(QAbstractButton) if b.text().strip() == text]


# --- themes and sizes -----------------------------------------------------------------------------


def ratio(a: str, b: str) -> float:
    def light(color: str) -> float:
        parts = (QColor(color).redF(), QColor(color).greenF(), QColor(color).blueF())
        r, g, b = ((c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("name", list(theme.THEMES))
def test_every_theme_can_be_read(name: str) -> None:
    t = theme.THEMES[name]
    least = 7.0 if name.startswith("contrast") else 4.5
    for back in (t.background, t.surface, t.surface_alt):
        for ink in (t.text, t.text_muted, t.info, t.ok, t.warning, t.error):
            assert ratio(ink, back) >= least - 0.6 * (ink not in (t.text, t.text_muted)), (
                ink,
                back,
            )
    assert ratio(t.accent_text, t.accent) >= least
    assert ratio(t.sidebar_text, t.sidebar) >= 7 and ratio(t.sidebar_muted, t.sidebar) >= 4.5
    assert ratio(t.text, t.accent_soft) >= least and ratio(t.text, t.selection) >= least


def test_the_lists_of_themes_are_the_same() -> None:
    assert {code for code, _ in THEMES} == set(config_module.THEMES) == {"system", *theme.THEMES}


def test_a_size_is_for_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QT_SCALE_FACTOR", raising=False)
    monkeypatch.delenv(app_module.OUR_SIZE, raising=False)
    opened: list[dict[str, str]] = []
    monkeypatch.setattr(app_module.subprocess, "Popen", lambda _, env, **__: opened.append(env))
    app_module.use_size(Config())
    assert "QT_SCALE_FACTOR" not in app_module.os.environ
    monkeypatch.setenv("QT_SCALE_FACTOR", "2")
    app_module.use_size(Config(size=130))
    assert app_module.os.environ["QT_SCALE_FACTOR"] == "2"  # whoever set it knows better
    app_module.open_again()
    assert opened[-1]["QT_SCALE_FACTOR"] == "2"
    monkeypatch.delenv("QT_SCALE_FACTOR")
    app_module.use_size(Config(size=130))
    assert app_module.os.environ["QT_SCALE_FACTOR"] == "1.3"
    app_module.open_again()
    assert "QT_SCALE_FACTOR" not in opened[-1]  # or the next one would keep the old size


@pytest.mark.parametrize(("kept", "room", "size"), [
    ("", (1920, 1080), (1240, 820)), ("1500x900", (1920, 1080), (1500, 900)),
    ("1500x900", (1366, 768), (1326, 708)), ("lixo", (1920, 1080), (1240, 820)),
])  # fmt: skip
def test_it_opens_as_it_was_closed(kept: str, room: tuple[int, int], size: tuple[int, int]) -> None:
    assert app_module.opening_size(Config(window=kept), QSize(*room)) == size


def test_the_size_asks_before_opening_again(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.show_screen("settings")
    page = window.settings
    [combo] = [c for c in page.findChildren(app_combo()) if c.accessibleName() == "Tamanho"]
    combo.setCurrentIndex(combo.findData(130))
    monkeypatch.setattr(dialogs, "confirm", lambda *_, **__: False)
    combo.activated.emit(combo.currentIndex())
    assert ctx.config.size == 100 and combo.currentData() == 100
    monkeypatch.setattr(dialogs, "confirm", lambda *_, **__: True)
    combo.setCurrentIndex(combo.findData(130))
    with qtbot.waitSignal(window.rebuild_requested) as asked:
        combo.activated.emit(combo.currentIndex())
    assert asked.args == ["size"] and ctx.config.size == 130


def app_combo() -> type[QWidget]:
    from ispbench.gui.widgets import Combo

    return Combo


# --- the menu and the home screen -----------------------------------------------------------------


def test_the_menu_folds_and_stays_folded(window: MainWindow, ctx: AppContext) -> None:
    window.resize(1200, 800)
    QApplication.processEvents()
    assert window.sidebar.width() == SIDE_WIDTH
    window.fold_menu.click()
    assert window.sidebar.width() == NARROW_WIDTH and ctx.config.menu == "narrow"
    window.show_screen("history")
    assert window.sidebar.width() == NARROW_WIDTH and window.fold_menu.isVisible()
    window.toggle_menu()
    assert window.sidebar.width() == SIDE_WIDTH and ctx.config.menu == "wide"


def test_the_person_chooses_the_home_screen(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    del two_scenarios
    assert written(window.home, "Vou jogar") and "Para que a sua internet serve" in said(
        window.home
    )
    menu = window.home.parts_menu()
    assert [a.text() for a in menu.actions()] and all(a.isChecked() for a in menu.actions())
    for action in menu.actions():
        action.setChecked(False)
    assert set(ctx.config.home_hidden) == {key for key, _ in PARTS}
    assert not written(window.home, "Vou jogar")
    assert "Para que a sua internet serve" not in said(window.home)
    assert written(window.home, "Testar agora")  # what the app is for stays
    window.home.parts_menu().actions()[0].setChecked(True)
    assert written(window.home, "Vou jogar") and "follow" not in ctx.config.home_hidden


# --- the settings ---------------------------------------------------------------------------------


def test_looking_for_a_setting(window: MainWindow) -> None:
    window.show_screen("settings")
    page = window.settings
    assert list(page.sections) == [key for key, *_ in SECTIONS]

    def shown() -> list[str]:
        return [key for key, card in page.sections.items() if not card.isHidden()]

    page.search.setText("PENDRIVE copia")
    assert shown() == ["backup"] and page.index.isHidden()
    page.search.setText("tema")
    assert "general" in shown() and len(shown()) < 4
    page.search.setText("xyzzy")
    assert shown() == [] and "Nada com estas palavras" in said(page)
    page.show_section("about")
    assert len(shown()) == len(SECTIONS) and not page.index.isHidden()


def test_ctrl_k_finds_a_setting(window: MainWindow) -> None:
    from ispbench.gui.finder import found

    [place] = [p for p in found(window._places(), "restaurar") if "backup" in p.name]
    place.go()
    assert window.pages.currentWidget() is window.settings


def test_the_notices_on_the_phone(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.show_screen("settings")
    page = window.settings
    card: Callable[[], QWidget] = lambda: page.sections["phone"]  # noqa: E731
    card().findChildren(QCheckBox)[0].click()
    topic = ctx.config.phone_topic
    assert phone.is_on(ctx.config) and topic in said(card())
    sent: list[tuple[str, int]] = []

    def send(config: Config, title: str, text: str, *, tries: int) -> bool:
        del title, text
        sent.append((config.phone_topic, tries))
        return False

    monkeypatch.setattr(phone, "send", send)
    written(card(), "Mandar um aviso de teste")[0].click()
    qtbot.waitUntil(lambda: "Não deu para mandar" in window.toast.text.text(), timeout=5000)
    assert sent == [(topic, 1)]
    written(card(), "Copiar")[0].click()
    assert QApplication.clipboard().text() == topic
    written(card(), "Sortear outro")[0].click()
    assert ctx.config.phone_topic != topic
    told: list[str] = []
    monkeypatch.setattr(dialogs, "inform", lambda _p, _t, text, **_: told.append(text))
    monkeypatch.setattr(QInputDialog, "getText", lambda *_, **__: ("http://exemplo.com", True))
    page.phone.choose_server()
    assert told and ctx.config.phone_server == config_module.NTFY
    monkeypatch.setattr(QInputDialog, "getText", lambda *_, **__: ("https://casa.exemplo/", True))
    page.phone.choose_server()
    assert ctx.config.phone_server == "https://casa.exemplo" and "casa.exemplo" in said(card())
    card().findChildren(QCheckBox)[0].click()
    assert not phone.is_on(ctx.config) and ctx.config.phone_topic  # the same one, if it comes back


# --- near the clock -------------------------------------------------------------------------------


def test_the_icon_near_the_clock(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    del two_scenarios
    monkeypatch.setattr(tray_module, "available", lambda: True)
    icon = tray_module.Tray(lambda: ctx)
    icon.update()
    assert not icon.shown  # nobody asked
    ctx.save_config(ctx.config.with_(tray=True))
    icon.update()
    assert icon.shown and "Mbps" in icon.icon.toolTip()

    def actions() -> dict[str, Callable[[], None]]:
        return {a.text(): a.trigger for a in icon.menu.actions() if a.text()}

    with qtbot.waitSignal(icon.test):
        actions()["Testar agora"]()
    actions()["Pausar as campanhas por 1 hora"]()
    assert courtesy.paused(ctx.config, datetime.now(UTC))
    icon.fill()
    actions()["Voltar com as campanhas"]()
    assert not courtesy.paused(ctx.config, datetime.now(UTC))

    window.stays = lambda: icon.shown
    gone: list[bool] = []
    window.left.connect(lambda: gone.append(True))
    window.close()
    assert window.isHidden() and not gone and ctx.db.runs.count()  # it is all still there
    window.show()
    icon.close()


def test_leaving_for_good(qtbot: QtBot, ctx: AppContext) -> None:
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    window.stays = lambda: True
    window.show()
    window.resize(1111, 777)
    with qtbot.waitSignal(window.left):
        assert window.leave()
    assert config_module.load().window == "1111x777"


# --- the news -------------------------------------------------------------------------------------


def test_the_news_of_a_version(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    del two_scenarios
    monkeypatch.setattr(updates, "brought_by_the_system", lambda: True)
    assert not news.has_news(ctx, "0.8.0") and not news.has_news(ctx, "0.10.0")
    assert news.has_news(ctx, "0.9.1")
    monkeypatch.setattr(news, "has_news", lambda c, _="": not c.config.news_seen)
    window.home.refresh()
    assert "Novidades da versão 0.9" in said(window.home)
    for _, _, _, where in news.NEWS:
        window._go(where)
        assert window.pages.currentWidget() is window.screens[where.partition(":")[0]]
    window.show_screen("home")
    written(window.home, "Entendi")[0].click()
    assert ctx.config.news_seen == "0.9" and "Novidades" not in said(window.home)
    assert not news.has_news(ctx, "0.9.0")


def test_a_newer_version_is_told_to_who_said_yes(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    del two_scenarios
    monkeypatch.setattr(updates, "brought_by_the_system", lambda: False)
    monkeypatch.setattr(news, "has_news", lambda _: False)
    window.home.refresh()
    assert "Avisar quando sair uma versão nova?" in said(window.home)
    written(window.home, "Avisar")[0].click()
    assert ctx.config.updates == "yes" and "Avisar quando" not in said(window.home)
    window._updates_known(ctx.config.with_(updates_found="9.9.9", updates_at="x"))
    assert "Saiu a versão 9.9.9" in said(window.home)
    assert window.update_button.isVisible() and "9.9.9" in window.update_button.text()
    written(window.home, "Pular esta versão")[0].click()
    assert "9.9.9" not in said(window.home) and ctx.config.updates_off == "9.9.9"
    assert not window.update_button.isVisible()


@pytest.mark.parametrize("kind", ["deb", "setup"])
def test_how_to_get_the_newer_version(
    window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    opened: list[str] = []
    monkeypatch.setattr("ispbench.gui.desktop.open_url", opened.append)
    monkeypatch.setattr(updates, "kind", lambda: kind)
    ctx.save_config(ctx.config.with_(updates_found="9.9.9"))
    window.show_screen("history")  # in sight from any screen
    window.update_button.click()
    dialog = window.findChild(UpdateDialog)
    assert dialog is not None and "9.9.9" in said(dialog)
    written(dialog, "Ver o que mudou")[0].click()
    assert opened.pop().endswith("/releases/tag/v9.9.9")
    dialog.now.click()
    if kind == "deb":
        assert QGuiApplication.clipboard().text() == updates.APT
        assert "Copiado" in said(dialog)
        written(dialog, "Pular esta versão")[0].click()
        assert not window.update_button.isVisible()
    else:
        assert opened == [updates.PAGE]


def test_the_app_was_updated_while_open(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    window.rebuild_requested.connect(asked.append)
    monkeypatch.setattr(updates, "replaced", lambda: True)
    window._each_minute()
    assert window.update_button.text().strip() == "Abrir a versão nova"
    dialog = window.show_update()
    assert dialog is not None and "já está instalada" in said(dialog)
    dialog.now.click()
    assert asked == ["size"]


def test_looking_for_a_version_now(
    window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "brought_by_the_system", lambda: False)
    window.show_screen("settings")
    monkeypatch.setattr(window, "show_update", lambda: None)
    assert written(window.settings, "Procurar agora")
    for answer, told in (("", "Não deu para saber"), ("0.0.1", "já tem a versão mais nova")):
        window._answered(answer)
        assert told in window.toast.text.text()
    ctx.save_config(ctx.config.with_(updates="no", updates_off="9.9.9"))
    window._answered("9.9.9")
    assert window.update_button.isVisible() and ctx.config.updates_off == ""


# --- what to leave out ----------------------------------------------------------------------------


def test_what_to_leave_out(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    del two_scenarios
    ids = [r.id for r in ctx.db.runs.select()][:3]
    ctx.db.conn.execute("UPDATE run SET flags = '[]'")
    ctx.db.conn.executemany("UPDATE run SET flags = '[\"vpn\"]' WHERE id = ?", [(i,) for i in ids])
    ctx.db.forget()
    window.show_screen("history")
    page = window.history
    page.show_everything()
    assert "3 destas medições" in said(page.clean_line)

    def leave_out(dialog: CleanupDialog) -> int:
        assert not dialog.go.isEnabled()
        dialog.boxes[0][0].setChecked(True)
        dialog.grab()
        return int(CleanupDialog.DialogCode.Accepted)

    def keep(dialog: CleanupDialog) -> int:
        dialog._as_they_are()
        return int(CleanupDialog.DialogCode.Accepted)

    monkeypatch.setattr(CleanupDialog, "exec", keep)
    page.clean_up()
    assert page.clean_line.isHidden() and ctx.undo() and not page.clean_line.isHidden()
    monkeypatch.setattr(CleanupDialog, "exec", leave_out)
    page.clean_up()
    assert {r.id for r in ctx.db.runs.select() if r.ignored} == set(ids)
    assert page.clean_line.isHidden() and ctx.undo()
    assert not any(r.ignored for r in ctx.db.runs.select())
