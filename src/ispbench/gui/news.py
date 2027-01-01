"""What is new, on the home screen: the news of a version just installed, a newer one to get, and
the question of whether to look for it. One at a time, and each goes away for good with a click."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from ispbench import __version__, updates
from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.gui.widgets import Card, button, column, label, link, row
from ispbench.i18n import N_, tr

VERSION = "1.0"
"""Whose news these are. Corrections of it (1.0.1) have none of their own."""
NEWS = (
    ("activity", N_("Acompanhar a campanha"),
     N_("Quando ela mede sozinha, o app mostra, e você vê os números ao vivo."), "campaigns"),
    ("gauge", N_("O seu normal"),
     N_("Cada resultado diz se está dentro do que é comum na sua casa."), "history"),
    ("copy", N_("Mandar um resultado"),
     N_("Abra uma medição e copie como texto ou como imagem, em Mais."), "history"),
    ("sparkles", N_("Aviso de versão nova"),
     N_("Aparece no menu, com o jeito de atualizar que serve para você."), "settings:about"),
)  # fmt: skip
"""A picture, a name, what it is for and where it is."""


def has_news(ctx: AppContext, version: str = __version__) -> bool:
    seen = ctx.config.news_seen
    return version.startswith(VERSION + ".") and not seen.startswith(VERSION) and not ctx.example


def _news(ctx: AppContext, go: Callable[[str], object], done: Callable[[], object]) -> Card:
    t = ctx.tokens
    card = Card(margins=(22, 18, 22, 18))

    def seen() -> None:
        ctx.save_config(ctx.config.with_(news_seen=VERSION))
        done()

    card.add(row(label(tr("Novidades da versão {v}").format(v=VERSION), "h3", wrap=False), None,
                 link(tr("Entendi"), seen)))  # fmt: skip
    for icon_name, name, text, where in NEWS:
        picture = QLabel()
        picture.setPixmap(icons.pixmap(icon_name, t.text_muted, 20))
        picture.setFixedWidth(26)
        line = row(picture, spacing=8)
        line.setAlignment(picture, Qt.AlignmentFlag.AlignVCenter)
        line.addLayout(column(label(tr(name), "strong"), label(tr(text), "small"), spacing=0), 1)
        see = link(tr("Ver"), lambda where=where: go(where))  # type: ignore[misc]
        see.setAccessibleName(f"{tr('Ver')}: {tr(name)}")
        line.addWidget(see)
        card.add(line)
    return card


def _newer(
    ctx: AppContext, version: str, how: Callable[[], object], done: Callable[[], object]
) -> Card:
    card = Card(margins=(22, 16, 22, 16))

    def not_this() -> None:
        ctx.save_config(ctx.config.with_(updates_off=version))
        done()

    card.add(label(tr("Saiu a versão {v}").format(v=version), "h3"))
    card.add(label(tr("Você usa a {v}. Nada seu se perde.").format(v=__version__), "muted"))
    card.add(row(button(tr("Como atualizar"), "primary", on_click=how),
                 link(tr("Pular esta versão"), not_this), None))  # fmt: skip
    return card


def _question(ctx: AppContext, done: Callable[[], object]) -> Card:
    card = Card(margins=(22, 16, 22, 16))

    def answer(what: str) -> None:
        ctx.save_config(ctx.config.with_(updates=what))
        done()

    card.add(label(tr("Avisar quando sair uma versão nova?"), "h3"))
    card.add(label(tr(
        "O app pergunta ao GitHub uma vez por dia, sem mandar nada seu. Dá para mudar em "
        "Configurações."
    ), "muted"))  # fmt: skip
    card.add(row(button(tr("Avisar"), "primary", on_click=lambda: answer("yes")),
                 button(tr("Não, obrigado"), on_click=lambda: answer("no")), None))  # fmt: skip
    return card


def card(ctx: AppContext, go: Callable[[str], object], done: Callable[[], object], *,
         measured_once: bool) -> QWidget | None:  # fmt: skip
    """What to say now, if anything. ``go`` also knows ``update``. ``done``: it was dealt with."""
    if ctx.example:
        return None
    if version := updates.newer(ctx.config):
        return _newer(ctx, version, lambda: go("update"), done)
    if has_news(ctx):
        return _news(ctx, go, done)
    if not ctx.config.updates and measured_once and not updates.brought_by_the_system():
        return _question(ctx, done)
    return None


def look(ctx: AppContext) -> object:
    """In a thread: the choices with what was found, or nothing when it is all as before."""
    found = updates.look_around(ctx.config, datetime.now(UTC))
    return found if found != ctx.config else None


__all__ = ["NEWS", "VERSION", "card", "has_news", "look"]
