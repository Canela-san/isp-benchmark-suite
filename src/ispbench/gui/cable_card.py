"""The port of the cable in words, for the home screen, the outages and a result: whether it holds
its speed, when it went down, and what to do about it (docs/metodologia.md, "Porta do cabo")."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QMenu

from ispbench import textfmt
from ispbench.analysis.cable import STEPS, Cable, Episode, episode_text, says
from ispbench.gui import icons
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Card, dots, label, link, row, tabular
from ispbench.i18n import tr

SHOWN = 6


def _lasted(episode: Episode) -> str:
    if episode.end is None:
        return tr("ainda está")
    text = textfmt.span(episode.seconds or 0) if (episode.seconds or 0) >= 60 else textfmt.seconds(
        episode.seconds
    )  # fmt: skip
    # From runs alone, it is only known that by the next one it was well.
    return text if episode.drops or not episode.runs else tr("até {time}").format(time=text)


def cable_card(
    tokens: Tokens, cable: Cable, *, delete: Callable[[Episode], object] | None = None
) -> Card:
    """All that is known of it, on the screen of the outages."""
    t = tokens
    card = Card(margins=(22, 18, 22, 18))
    card.setObjectName("cableCard")
    title, text = says(cable)
    picture = QLabel()
    color = t.error if cable.down else t.warning if cable.slowed else t.ok
    picture.setPixmap(icons.pixmap("ethernet-port", color, 20))
    head = row(picture, label(title, "h3"), spacing=10)
    head.setStretch(1, 1)
    card.add(head)
    card.add(label(text, "muted"))
    if cable.episodes:
        table = QGridLayout()
        table.setHorizontalSpacing(18)
        table.setVerticalSpacing(8)
        table.setColumnStretch(3, 1)
        for index, episode in enumerate(cable.episodes[:SHOWN]):
            when = textfmt.when(episode.start.astimezone())
            table.addWidget(tabular(label(when, wrap=False)), index, 0)
            table.addWidget(label(episode_text(episode), "strong", wrap=False), index, 1)
            table.addWidget(tabular(label(_lasted(episode), wrap=False)), index, 2)
            note = textfmt.runs(episode.runs) if episode.runs else ""
            table.addWidget(label(note, "small", wrap=False), index, 3)
            if delete is not None and episode.drops:
                menu = QMenu()
                menu.addAction(tr("Não foi problema: apagar"), partial(delete, episode))
                table.addWidget(
                    dots(menu, tr("Mais ações para {when}").format(when=when), t), index, 4
                )
        card.add(table)
        if len(cable.episodes) > SHOWN:
            rest = len(cable.episodes) - SHOWN
            card.add(label(tr("E mais {n} antes.").format(n=rest), "small"))
    if cable.slowed:
        card.add(advice(tokens))
    return card


def advice(tokens: Tokens) -> Card:
    """What to do, one thing at a time."""
    del tokens
    box = Card("quiet", margins=(16, 12, 16, 14))
    box.body.setSpacing(6)
    box.add(label(tr("O que fazer, do mais fácil ao mais trabalhoso"), "strong"))
    for number, step in enumerate(STEPS, start=1):
        mark = tabular(label(f"{number}.", "muted", wrap=False))
        words = label(tr(step))
        line = row(mark, words, spacing=8)
        line.setStretch(1, 1)
        line.setAlignment(mark, Qt.AlignmentFlag.AlignTop)
        box.add(line)
    return box


def cable_notice(
    tokens: Tokens, cable: Cable, see: Callable[[], object], hide: Callable[[], object]
) -> Card:
    """The short one, on the home screen."""
    card = Card(margins=(22, 18, 22, 18))
    card.setObjectName("cableNotice")
    title, text = says(cable)
    picture = QLabel()
    picture.setPixmap(
        icons.pixmap("ethernet-port", tokens.error if cable.down else tokens.warning, 20)
    )
    head = row(picture, label(title, "h3"), spacing=10)
    head.setStretch(1, 1)
    card.add(head)
    card.add(label(text))
    card.add(row(link(tr("O que fazer"), see), link(tr("Já resolvi"), hide), None, spacing=18))
    return card


__all__ = ["advice", "cable_card", "cable_notice"]
