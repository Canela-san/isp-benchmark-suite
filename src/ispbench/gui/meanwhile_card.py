"""The card of the home screen that says what happened since the person was last here."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QWidget

from ispbench import textfmt
from ispbench.gui.widgets import Card, Flow, column, label, link, row, tabular
from ispbench.i18n import tr, trn
from ispbench.meanwhile import Meanwhile
from ispbench.usual import Side


def _fact(name: str, value: str, note: str = "") -> QWidget:
    holder = QWidget()
    lines = column(
        label(name, "small", wrap=False), tabular(label(value, "number", wrap=False)), spacing=2
    )
    if note:
        lines.addWidget(label(note, "small", wrap=False))
    lines.addStretch(1)
    holder.setLayout(lines)
    holder.setAccessibleName(f"{name}: {value}. {note}".strip())
    return holder


def side_text(side: Side | None) -> str:
    return {
        Side.BELOW: tr("abaixo do normal daqui"),
        Side.INSIDE: tr("dentro do normal daqui"),
        Side.ABOVE: tr("acima do normal daqui"),
        None: "",
    }[side]


def facts(found: Meanwhile) -> list[tuple[str, str, str]]:
    """A name, a value and a note of each."""
    told = []
    if found.runs:
        told.append((tr("Medições"), str(found.runs), ""))
    by = f" · {found.connection}" if found.connection else ""
    if found.download_mbps is not None:
        told.append((tr("Download") + by, textfmt.mbps(found.download_mbps),
                     side_text(found.download_side)))  # fmt: skip
    if found.latency_ms is not None:
        told.append((tr("Latência") + by, textfmt.ms(found.latency_ms), ""))
    if found.falls:
        told.append((
            tr("Quedas"), str(found.falls),
            tr("{time} sem internet").format(time=textfmt.seconds(found.down_s)),
        ))  # fmt: skip
    if found.cable_drops:
        times = trn("{n} vez", "{n} vezes", found.cable_drops).format(n=found.cable_drops)
        told.append((tr("Cabo mais lento"), times, ""))
    return told


def meanwhile_card(
    found: Meanwhile, go: Callable[[str], object], done: Callable[[], object]
) -> Card:
    """``go`` takes the name of a screen; ``done``, when the person has seen it."""
    card = Card(margins=(22, 18, 22, 18))
    card.body.setSpacing(12)
    since = label(
        tr("Desde {when}").format(when=textfmt.ago(found.since.astimezone())), "small", wrap=False
    )
    card.add(row(label(tr("Enquanto você esteve fora"), "h3", wrap=False), since, None,
                 link(tr("Entendi"), done), spacing=10))  # fmt: skip
    line = Flow(36)
    told = [_fact(*each) for each in facts(found)]
    tallest = max((each.sizeHint().height() for each in told), default=0)
    for each in told:
        each.setMinimumHeight(tallest)  # the numbers stay on the same line
        line.addWidget(each)
    card.add(line)
    links = []
    if found.runs:
        links.append(link(tr("Ver as medições"), lambda: go("history")))
    if found.falls or found.cable_drops:
        links.append(link(tr("Ver as quedas"), lambda: go("outages")))
    card.add(row(*links, None, spacing=16))
    return card


__all__ = ["facts", "meanwhile_card", "side_text"]
