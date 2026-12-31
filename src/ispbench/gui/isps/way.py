"""Caminho: whether the ISP gets in the way, by which networks the data goes, and what a VPN
costs."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from ispbench import textfmt
from ispbench.analysis.compare import Comparison, Outcome
from ispbench.analysis.metrics import HIGHER_IS_BETTER, LABELS
from ispbench.analysis.paths import Way
from ispbench.deciding import Side
from ispbench.domain import NetworkCheck
from ispbench.domain.clock import parse_utc
from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.gui.measure import MeasureProcess
from ispbench.gui.widgets import Card, Flow, button, column, grid, hline, label, row, tabular
from ispbench.i18n import tr
from ispbench.targets import label as target_name
from ispbench.tools import interference

VPN_RUNS = 3
"""Of each side before the numbers say something."""


def check_card(ctx: AppContext, last: NetworkCheck | None, process: MeasureProcess,
               start: Any) -> Card:  # fmt: skip
    t = ctx.tokens
    card = Card(margins=(22, 18, 22, 18))
    going = process.running
    text = tr("Conferindo… leva até meio minuto") if going else (
        tr("Conferir de novo") if last else tr("Conferir agora"))  # fmt: skip
    go = button(text, None if last else "primary", icon_name="refresh-cw", tokens=t, on_click=start)
    go.setEnabled(not going)
    card.add(row(label(tr("A operadora atrapalha?"), "h3", wrap=False), None, go))
    if last is None:
        card.add(label(tr(
            "O app confere se o DNS inventa endereços, se o IPv6 funciona e se há portas "
            "fechadas, e descobre por quais redes os dados passam. Para isso, pergunta ao Team "
            "Cymru, por DNS, de quem é cada equipamento do caminho."
        ), "muted"))  # fmt: skip
        return card
    when = textfmt.ago(parse_utc(last.at).astimezone())
    card.add(label(tr("Conferido {when}.").format(when=when), "small"))
    looks = {"ok": ("circle-check", t.ok, tr("Certo")), "note": ("info", t.info, tr("Nota")),
             "bad": ("triangle-alert", t.warning, tr("Atenção"))}  # fmt: skip
    for index, found in enumerate(interference.findings(last.data)):
        if index:
            card.add(hline())
        icon_name, color, word = looks[found.level]
        picture = QLabel()
        picture.setPixmap(icons.pixmap(icon_name, color, 18))
        picture.setAccessibleName(word)
        picture.setFixedWidth(22)
        line = row(picture, spacing=8)
        line.setAlignment(picture, Qt.AlignmentFlag.AlignTop)
        line.addLayout(column(label(found.title, "strong"), label(found.text, "small"), spacing=1),
                       1)  # fmt: skip
        card.add(line)
    return card


def _chain(names: Sequence[str]) -> QWidget:
    """``Casa > Operadora > Google``, going on to the next line like words."""
    holder = QWidget()
    flow = Flow()
    for index, name in enumerate(names):
        if index:
            flow.addWidget(label("→", "muted", wrap=False))
        flow.addWidget(label(name, "pill" if index else "pill-accent", wrap=False))
    holder.setLayout(flow)
    holder.setAccessibleName(", ".join(names))
    return holder


def ways_card(side: Side, last: NetworkCheck | None, ways: Sequence[Way]) -> Card | None:
    chains = interference.ways(last.data) if last is not None else []
    chains = [(name, hops) for name, hops in chains if hops]
    if not chains and not ways:
        return None
    card = Card(margins=(22, 18, 22, 18))
    card.add(label(tr("Por onde os dados passam"), "h3"))
    mine = side.scenario.isp_name or side.name
    for name, hops in chains:
        names = [tr("Sua casa"), mine]
        names += [h.name for h in hops if h.asn != side.scenario.isp_asn and h.name != mine]
        card.add(label(tr("Até {place}").format(place=name), "label"))
        card.add(_chain(names))
    around = [w for w in ways if w.around]
    for way in around:
        card.add(label(tr(
            "{target}: o mais rápido foi {ms}, muito para um servidor em São Paulo. Os dados podem "
            "estar dando a volta por fora do país. Numa internet por satélite, é a distância."
        ).format(target=target_name(way.target_id), ms=textfmt.ms(way.best_ms))))  # fmt: skip
    changed = sorted({d for w in ways for d in w.changes}, reverse=True)
    if changed:
        days = ", ".join(textfmt.day(d) for d in changed[:6])
        card.add(label(tr("O caminho mudou em: {days}.").format(days=days), "muted"))
    elif any(w.days >= 4 for w in ways):
        count = max(w.days for w in ways)
        card.add(label(tr("O caminho é o mesmo há {n} dias medidos.").format(n=count), "muted"))
    return card


def vpn_card(ctx: AppContext, side: Side, found: Comparison | None) -> Card:
    card = Card(margins=(22, 18, 22, 18))
    card.add(label(tr("Com e sem VPN"), "h3"))
    if found is None or len(side.vpn) < VPN_RUNS:
        left = VPN_RUNS - len(side.vpn)
        card.add(label(tr(
            "É a VPN da empresa ou a internet? Ligue a VPN e meça {n} vezes, em horas diferentes. "
            "O app percebe sozinho que ela está ligada e compara com as medições sem ela."
        ).format(n=left), "muted"))  # fmt: skip
        return card
    table = grid(4, 8)
    table.setHorizontalSpacing(22)
    table.setColumnStretch(0, 2)
    for place, name in enumerate(("", tr("Sem VPN"), tr("Com VPN"), tr("A VPN…"))):
        table.addWidget(label(name, "label", wrap=False), 0, place)
        if place:
            table.setColumnStretch(place, 1)
    for line, each in enumerate(found.measured, start=1):
        unit = LABELS[each.metric][1]
        table.addWidget(label(tr(LABELS[each.metric][0]), "strong"), line, 0)
        for place, value in ((1, each.value_a), (2, each.value_b)):
            table.addWidget(tabular(label(textfmt.unit(value, unit), wrap=False)), line, place)
        table.addWidget(label(_cost(each.metric, each.outcome, each.value_a, each.value_b),
                              "small"), line, 3)  # fmt: skip
    card.add(table)
    card.add(label(tr("{a} sem VPN e {b} com ela.").format(
        a=textfmt.runs(len(side.runs)), b=textfmt.runs(len(side.vpn))), "small"))  # fmt: skip
    return card


def _cost(metric: str, outcome: Outcome, a: float | None, b: float | None) -> str:
    if a is None or b is None or outcome is Outcome.SAME:
        return tr("não muda")
    diff, more = abs(b - a), b > a
    if metric in HIGHER_IS_BETTER:
        share = textfmt.pct(100 * diff / a, 0) if a else textfmt.DASH
        text = (tr("dá {size} a mais") if more else tr("tira {size}")).format(size=share)
    else:
        size = textfmt.unit(diff, LABELS[metric][1])
        text = (tr("soma {size}") if more else tr("tira {size}")).format(size=size)
    few = outcome in (Outcome.FEW_DATA, Outcome.INCONCLUSIVE)
    return f"{text} ({tr('ainda sem certeza')})" if few else text


__all__ = ["VPN_RUNS", "check_card", "vpn_card", "ways_card"]
