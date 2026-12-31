"""Placar: each ISP, and the five questions."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import partial

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QFrame,
    QLabel,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ispbench import textfmt
from ispbench.analysis.scoreboard import LIKES, MARKS, Mark, ahead, overall
from ispbench.analysis.verdicts import Level
from ispbench.deciding import Found, Side
from ispbench.domain import Medium, Scenario
from ispbench.domain.clock import utc_now
from ispbench.gui.context import AppContext
from ispbench.gui.isps.rulers import Lane, Ruler
from ispbench.gui.theme import level_color, scenario_color
from ispbench.gui.widgets import (
    Card,
    Combo,
    SpeedBox,
    button,
    column,
    dots,
    grid,
    hline,
    label,
    level_badge,
    link,
    row,
    tabular,
)
from ispbench.i18n import language, tr, trn


def side_color(found: Found, side: Side) -> str:
    return scenario_color(side.scenario.color, found.sides.index(side))


def key_dot(color: str, size: int = 12) -> QLabel:
    dot = QLabel()
    dot.setFixedSize(size, size)
    dot.setStyleSheet(f"background: {color}; border-radius: {size // 2}px;")
    return dot


def measured_text(side: Side) -> str:
    """``Por cabo · 22 dias · 258 medições``."""
    if not side.runs:
        return tr("Ainda sem medições.")
    how = {Medium.ETHERNET: tr("Por cabo"), Medium.WIFI: tr("Por Wi-Fi")}.get(
        side.medium or Medium.ANY, tr("Cabo e Wi-Fi juntos")
    )
    text = f"{how}: {textfmt.runs_and_days(side.facts.runs, side.facts.days)}."
    if side.left_out:
        text += " " + trn(
            "{n} por Wi-Fi ficou de fora.", "{n} por Wi-Fi ficaram de fora.", side.left_out
        ).format(n=side.left_out)  # fmt: skip
    return text


def best_at(found: Found, side: Side) -> list[str]:
    """The questions in which it is better than every other, for sure."""
    others = [s for s in found.sides if s is not side and s.board.any]
    names = []
    for mark in MARKS:
        mine = side.board.of(mark.key)
        results = [ahead(mine, other.board.of(mark.key)) for other in others]
        if results and all(r == -1 for r in results):
            names.append(mark.title)
    return names


class PriceDialog(QDialog):
    """What the plan costs. It stays in this computer."""

    def __init__(self, ctx: AppContext, parent: QWidget, scenario: Scenario) -> None:
        super().__init__(parent)
        self.ctx, self.scenario = ctx, scenario
        self.setWindowTitle(tr("Preço do plano"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(label(tr("Preço do plano"), "h2"))
        layout.addWidget(label(tr(
            "Serve para comparar o que cada operadora custa. Fica só neste computador: não vai "
            "em relatórios nem em arquivos exportados."
        ), "muted"))  # fmt: skip
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.symbol = QLineEdit(ctx.config.currency or ("$" if language() == "en" else "R$"))
        self.symbol.setMaxLength(4)
        self.symbol.setMaximumWidth(80)
        self.symbol.setAccessibleName(tr("Moeda"))
        self.month = self._money(tr("Por mês"), scenario.price_month)
        self.setup = self._money(tr("Instalação ou adesão"), scenario.price_setup)
        self.contract = QSpinBox()
        self.contract.setRange(0, 60)
        self.contract.setSpecialValueText(tr("sem fidelidade"))
        self.contract.setSuffix(" " + tr("meses"))
        self.contract.setValue(scenario.contract_months or 0)
        self.contract.setMinimumWidth(150)
        self.contract.setAccessibleName(tr("Fidelidade"))
        form.addRow(tr("Por mês"), self.month)
        form.addRow(tr("Instalação ou adesão"), self.setup)
        form.addRow(tr("Fidelidade"), self.contract)
        form.addRow(tr("Moeda"), self.symbol)
        layout.addLayout(form)
        layout.addStretch(1)
        self.save = button(tr("Salvar"), "primary", on_click=self._save)
        self.save.setDefault(True)
        layout.addLayout(row(None, button(tr("Cancelar"), on_click=self.reject), self.save))
        self.resize(500, max(layout.totalHeightForWidth(500), layout.sizeHint().height()))
        self.month.setFocus()

    def _money(self, name: str, value: float | None) -> SpeedBox:
        box = SpeedBox(name)
        box.setLocale(QLocale(language()))
        box.setDecimals(2)
        box.setSuffix("")
        box.setSingleStep(10)
        box.setValue(value or 0)
        box.setMinimumWidth(150)
        return box

    def _save(self) -> None:
        self.ctx.db.scenarios.update(replace(
            self.scenario,
            price_month=self.month.value() or None,
            price_setup=self.setup.value() or None,
            contract_months=self.contract.value() or None,
            updated_at=utc_now(),
        ))  # fmt: skip
        usual = "$" if language() == "en" else "R$"
        symbol = self.symbol.text().strip()
        self.ctx.save_config(self.ctx.config.with_(currency="" if symbol == usual else symbol))
        self.accept()


def ask_price(ctx: AppContext, parent: QWidget, scenario: Scenario) -> None:
    fresh = ctx.db.scenarios.get(scenario.id)
    if fresh is None:
        return
    dialog = PriceDialog(ctx, parent, fresh)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        ctx.data_changed.emit()
    dialog.deleteLater()


def isp_card(ctx: AppContext, parent: QWidget, found: Found, side: Side) -> Card:
    t = ctx.tokens
    card = Card(margins=(18, 16, 18, 16))
    card.body.setSpacing(6)
    name = label(side.name, "strong")
    name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    menu = QMenu()
    menu.addAction(tr("Preço do plano…"), partial(ask_price, ctx, parent, side.scenario))
    head = row(key_dot(side_color(found, side)), name,
               dots(menu, tr("Mais ações de {name}").format(name=side.name), t))  # fmt: skip
    card.add(head)
    whole = overall(side.board, ctx.config.likes)
    if whole is not None:
        big = tabular(label(textfmt.number(whole.score, 1), "h1", wrap=False))
        shown = round(whole.score, 1)
        steps = ((8.5, Level.GREAT), (6.5, Level.GOOD), (4.0, Level.FAIR))
        level = next((lv for least, lv in steps if shown >= least), Level.POOR)
        big.setStyleSheet(f"color: {level_color(t, level)};")
        words = column(level_badge(level, t), label(tr("no que importa para você"), "small"),
                       spacing=0)  # fmt: skip
        line = row(big, spacing=12)
        line.addLayout(words, 1)
        card.add(line)
        if whole.missing:
            names = ", ".join(m.title for m in MARKS if m.key in whole.missing)
            card.add(label(tr("Ainda sem: {names}.").format(names=names), "small"))
    elif side.board.any and len(found.sides) > 1:
        wins = best_at(found, side)
        card.add(label(tr("Melhor em: {names}.").format(names=", ".join(wins)) if wins
                       else tr("Sem vantagem clara sobre as outras."), "lead"))  # fmt: skip
    card.add(label(measured_text(side), "small"))
    price = side.price
    if price is None:
        ask = link(tr("Dizer quanto custa"), partial(ask_price, ctx, parent, side.scenario))
        card.add(row(ask, None))
    else:
        symbol = ctx.config.currency
        text = tr("{price} por mês").format(price=textfmt.money(price.month, symbol))
        card.add(label(text, "strong"))
        if price.of_each_mbps is not None:
            card.add(label(tr("{price} por Mbps que chega no horário de pico").format(
                price=textfmt.money(price.of_each_mbps, symbol)), "small"))  # fmt: skip
    card.body.addStretch(1)
    return card


class Question(QFrame):
    """One of the five: what it asks, the mark of each ISP, and how much it matters."""

    def __init__(self, ctx: AppContext, found: Found, sides: Sequence[Side], mark: Mark,
                 liked: Callable[[str, int], None]) -> None:  # fmt: skip
        super().__init__()
        t = ctx.tokens
        self.found, self.sides, self.mark = found, sides, mark
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 4, 0, 4)
        body.setSpacing(8)
        title = label(mark.title, "strong", wrap=False)
        words = QWidget()
        inside = column(title, label(tr(mark.asks), "small"), spacing=2)
        words.setLayout(inside)
        words.setFixedWidth(190)
        self.more = link(tr("Ver de onde vem"), self.unfold)
        self.more.setAccessibleName(tr("Ver de onde vem a nota de {name}").format(name=mark.title))
        self.more.setStyleSheet("padding: 2px 0; margin: 0;")
        inside.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        self.ruler = Ruler(t, [Lane(s.name, side_color(found, s), s.board.of(mark.key))
                               for s in sides])  # fmt: skip
        self.likes = Combo()
        self.likes.setAccessibleName(tr("O quanto importa: {name}").format(name=mark.title))
        for value, name in LIKES.items():
            self.likes.addItem(tr(name), value)
        self.likes.setCurrentIndex(max(0, self.likes.findData(ctx.config.likes.get(mark.key, 0))))
        self.likes.activated.connect(lambda i: liked(mark.key, int(self.likes.itemData(i))))
        self.line = row(words, self.ruler, self.likes, spacing=18)
        self.line.setStretch(1, 1)
        body.addLayout(self.line)
        self.parts: QWidget | None = None
        self.tokens = t

    def unfold(self) -> None:
        if self.parts is not None:
            self.parts.setVisible(self.parts.isHidden())
        else:
            self.parts = self._parts()
            layout = self.layout()
            assert layout is not None  # noqa: S101 - made above
            layout.addWidget(self.parts)
        self.more.setText(tr("Ver de onde vem") if self.parts.isHidden() else tr("Esconder"))

    def _parts(self) -> QWidget:
        holder = Card(role="quiet", margins=(16, 12, 16, 12))
        table = grid(len(self.sides) + 1, 8)
        table.setHorizontalSpacing(20)
        table.setColumnStretch(0, 3)
        for place, side in enumerate(self.sides, start=1):
            table.setColumnStretch(place, 2)
            table.addWidget(label(side.name, "label"), 0, place)
        for line, part in enumerate(self.mark.parts, start=1):
            table.addLayout(column(label(part.title, "strong"), label(tr(part.help), "small"),
                                   spacing=0), line, 0)  # fmt: skip
            for place, side in enumerate(self.sides, start=1):
                result = side.board.of(self.mark.key)
                got = next((p for p in result.parts if p.part.key == part.key), None)
                if got is None:
                    table.addWidget(label(textfmt.DASH, "muted"), line, place)
                    continue
                value = tabular(label(textfmt.unit(got.value, part.unit), "strong", wrap=False))
                note = tr("nota {mark}").format(mark=textfmt.number(got.score / 10, 1))
                table.addLayout(column(value, label(note, "small", wrap=False), spacing=0),
                                line, place, Qt.AlignmentFlag.AlignTop)  # fmt: skip
        holder.add(table)
        return holder


def questions(ctx: AppContext, found: Found, liked: Callable[[str, int], None]) -> Card:
    card = Card(margins=(22, 18, 22, 18))
    card.add(row(label(tr("As cinco perguntas"), "h3", wrap=False), None,
                 label(tr("Importa para você?"), "label", wrap=False)))  # fmt: skip
    sides = [s for s in found.sides if s.runs]
    for index, mark in enumerate(MARKS):
        if index:
            card.add(hline())
        card.add(Question(ctx, found, sides, mark, liked))
    card.add(label(tr(
        "Cada nota vai de 0 a 10. A faixa em volta do ponto mostra até onde ela pode mudar com "
        "mais dias medidos: se duas faixas se encontram, ainda é empate."
    ), "small"))  # fmt: skip
    return card


__all__ = ["PriceDialog", "Question", "ask_price", "best_at", "isp_card", "key_dot",
           "measured_text", "questions", "side_color"]  # fmt: skip
