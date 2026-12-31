"""Comparar: two ISPs, what is missing for the comparison to be fair, and who wins what."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from ispbench import textfmt
from ispbench.analysis.fairness import GOOD_DAYS, Check, State
from ispbench.analysis.price import Change
from ispbench.analysis.scoreboard import MARKS
from ispbench.deciding import Found, Versus
from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.gui.isps.marks import side_color
from ispbench.gui.isps.rulers import Butterfly
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import (
    Card,
    NameCombo,
    Page,
    button,
    column,
    grid,
    label,
    row,
)
from ispbench.i18n import tr, trn

STEP_ICONS = {"measure": "gauge", "cable": "ethernet-port", "week": "calendar-days",
              "settle": "calendar-days", "done": "check"}  # fmt: skip


def pickers(found: Found, pair: tuple[str, str], chosen: Callable[[str, str], None]) -> QWidget:
    """The two ISPs, one against the other."""
    holder = QWidget()
    combos = []
    for side, name in enumerate((tr("Primeira operadora"), tr("Segunda operadora"))):
        combo = NameCombo()
        combo.setAccessibleName(name)
        combo.setMinimumWidth(210)
        for each in found.sides:
            combo.addItem(each.name, each.scenario.id)
        combo.setCurrentIndex(max(0, combo.findData(pair[side])))
        combos.append(combo)

    def pick(changed: int, _: int = 0) -> None:
        now = [str(c.currentData()) for c in combos]
        if now[0] == now[1]:  # the other one takes the place of the one that was here
            now[1 - changed] = pair[changed]
        chosen(now[0], now[1])

    for index, combo in enumerate(combos):
        combo.activated.connect(partial(pick, index))
    line = row(combos[0], label(tr("contra"), "muted", wrap=False), combos[1], None)
    holder.setLayout(line)
    return holder


def step_card(ctx: AppContext, found: Versus, actions: list[QWidget]) -> Card:
    """The one thing to do next, with how far each side is."""
    t, step = ctx.tokens, found.guide.step
    card = Card(margins=(22, 18, 22, 18))
    done = step.kind == "done"
    picture = QLabel()
    picture.setPixmap(icons.pixmap(STEP_ICONS.get(step.kind, "flag"), t.accent_text, 22))
    picture.setFixedSize(44, 44)
    picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
    picture.setStyleSheet(f"background: {t.accent}; border-radius: 12px;")
    title = tr("Próximo passo") if not done else tr("Os dois lados têm dias suficientes")
    words = column(label(title, "label"), label(step.text, "h3"), spacing=2)
    line = row(picture, spacing=14)
    line.addLayout(words, 1)
    card.add(line)
    if not done:
        states = []
        for side, left in zip((found.a, found.b), found.guide.left, strict=True):
            days = trn("{n} dia", "{n} dias", side.facts.days).format(n=side.facts.days)
            states.append(tr("{name}: {days} de {goal}").format(
                name=side.name, days=days, goal=GOOD_DAYS) if left else tr(
                "{name}: {days}, completo").format(name=side.name, days=days))  # fmt: skip
        card.add(label(". ".join(states) + ".", "muted"))
    if actions:
        card.add(row(*actions, None))
    return card


def _check(t: Tokens, check: Check) -> QWidget:
    names = {State.OK: ("circle-check", t.ok, tr("Certo")),
             State.WARN: ("triangle-alert", t.warning, tr("Atenção")),
             State.MISSING: ("circle-x", t.error, tr("Falta"))}  # fmt: skip
    icon_name, color, word = names[check.state]
    holder = QWidget()
    picture = QLabel()
    picture.setPixmap(icons.pixmap(icon_name, color, 18))
    picture.setAccessibleName(word)
    picture.setFixedWidth(20)
    line = row(picture, spacing=10)
    line.setAlignment(picture, Qt.AlignmentFlag.AlignTop)
    line.addLayout(column(label(check.title, "strong"), label(check.text, "small"), spacing=1), 1)
    holder.setLayout(line)
    return holder


def checks_card(ctx: AppContext, page: Page, found: Versus) -> Card:
    card = Card(margins=(22, 18, 22, 18))
    good = found.guide.fair
    title = tr("A comparação é justa") if good else tr("O que pode atrapalhar a comparação")
    card.add(label(title, "h3"))
    # What asks for attention comes first.
    order = {State.MISSING: 0, State.WARN: 1, State.OK: 2}
    checks = sorted(found.guide.checks, key=lambda c: order[c.state])
    card.add(page.flow([_check(ctx.tokens, c) for c in checks], most=2, spacing=16))
    return card


def money_lines(change: Change, now: str, then: str, symbol: str) -> list[str]:
    """What leaving one for the other does to the bill."""
    size = textfmt.money(abs(change.month), symbol)
    if abs(change.month) < 0.005:
        lines = [tr("As duas custam o mesmo por mês.")]
    elif change.month < 0:
        lines = [tr("{then} custa {size} a menos por mês do que {now}.").format(
            then=then, now=now, size=size)]  # fmt: skip
    else:
        lines = [tr("{then} custa {size} a mais por mês do que {now}.").format(
            then=then, now=now, size=size)]  # fmt: skip
    year = textfmt.money(abs(change.first_year), symbol, 0)
    if change.pays_off_in is not None:
        lines.append(trn(
            "A instalação se paga em {n} mês.", "A instalação se paga em {n} meses.",
            change.pays_off_in,
        ).format(n=change.pays_off_in))  # fmt: skip
    if abs(change.first_year) >= 1:
        lines.append(
            (tr("No primeiro ano, mudar economiza {size}.") if change.first_year < 0
             else tr("No primeiro ano, mudar custa {size} a mais.")).format(size=year)
        )  # fmt: skip
    return lines


def wins_text(found: Versus) -> str:
    """Who wins, in a sentence."""
    names = (found.a.name, found.b.name)
    titles = {m.key: m.title.casefold() for m in MARKS}
    parts = []
    for sign, name in ((-1, names[0]), (1, names[1])):
        won = [titles[k] for k, w in found.wins.items() if w == sign]
        if won:
            text = ", ".join(won[:-1]) + tr(" e ") + won[-1] if len(won) > 1 else won[0]
            parts.append(tr("{name} é melhor em {what}").format(name=name, what=text))
    drawn = [titles[k] for k, w in found.wins.items() if w == 0]
    if not parts:
        return tr("Nas notas, ainda é empate.") if drawn else tr(
            "Ainda não há notas para comparar.")  # fmt: skip
    if drawn:
        parts.append(tr("empate em {what}").format(what=", ".join(drawn)))
    return "; ".join(parts) + "."


def result_card(ctx: AppContext, found: Found, versus: Versus, *, numbers: Callable[[], object],
                report: Callable[[], object]) -> Card:  # fmt: skip
    card = Card(margins=(22, 18, 22, 18))
    card.add(label(tr("Quem ganha em quê"), "h3"))
    card.add(label(wins_text(versus), "lead"))
    if any(w is not None for w in versus.wins.values()):
        a, b = versus.a, versus.b
        rows = [(m, b.board.of(m.mark.key), versus.wins[m.mark.key]) for m in a.board.marks]
        card.add(Butterfly(ctx.tokens, (side_color(found, a), side_color(found, b)),
                           (a.name, b.name), rows))  # fmt: skip
        card.add(label(tr(
            "Quem perde fica cinza só quando a diferença é maior do que a dúvida das duas notas."
        ), "small"))  # fmt: skip
    if versus.comparison.measured:
        card.add(label(tr("Número a número: {text}").format(
            text=versus.comparison.summary(versus.a.name, versus.b.name)), "muted"))  # fmt: skip
    card.add(row(button(tr("Ver todos os números"), icon_name="chart-column", tokens=ctx.tokens,
                        on_click=numbers),
                 button(tr("Relatório dos dois"), icon_name="file-text", tokens=ctx.tokens,
                        on_click=report), None))  # fmt: skip
    return card


def money_card(ctx: AppContext, versus: Versus, ask: Callable[[int], object]) -> Card:
    card = Card(margins=(22, 18, 22, 18))
    card.add(label(tr("No bolso"), "h3"))
    if versus.change is not None:
        for index, line in enumerate(money_lines(versus.change, versus.a.name, versus.b.name,
                                                 ctx.config.currency)):  # fmt: skip
            card.add(label(line, "lead" if not index else "muted"))
        months = versus.a.scenario.contract_months
        if months:
            card.add(label(tr(
                "{name} tem fidelidade de {n} meses: veja a multa antes de sair."
            ).format(name=versus.a.name, n=months), "small"))  # fmt: skip
        return card
    card.add(label(tr("Diga quanto custa cada plano para comparar também o preço."), "muted"))
    asks: list[QWidget] = []
    for index, side in enumerate((versus.a, versus.b)):
        if side.price is None:
            asks.append(button(tr("Preço de {name}").format(name=side.name),
                               on_click=partial(ask, index)))  # fmt: skip
    stack = grid(1, 8)
    for index, each in enumerate(asks):
        stack.addWidget(each, index, 0, Qt.AlignmentFlag.AlignLeft)
    card.add(stack)
    return card


__all__ = ["checks_card", "money_card", "money_lines", "pickers", "result_card", "step_card",
           "wins_text"]  # fmt: skip
