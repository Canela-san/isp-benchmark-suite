"""O que mudou: today against the last weeks, the month in a few numbers, and since when each thing
is as it is."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QWidget

from ispbench import textfmt
from ispbench.analysis.changes import Change, Today
from ispbench.analysis.metrics import HIGHER_IS_BETTER, LABELS
from ispbench.deciding import News, Side
from ispbench.domain import Milestone
from ispbench.domain.clock import parse_utc
from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Card, Combo, Page, button, column, hline, label, row, tabular
from ispbench.i18n import N_, tr, trn

MONTHS = (
    N_("janeiro"), N_("fevereiro"), N_("março"), N_("abril"), N_("maio"), N_("junho"),
    N_("julho"), N_("agosto"), N_("setembro"), N_("outubro"), N_("novembro"), N_("dezembro"),
)  # fmt: skip
NEAR = timedelta(days=3)
"""An event this close to a change may be why."""


def month_name(month: str) -> str:
    """``dezembro de 2026``."""
    year, number = month.split("-")
    return tr("{month} de {year}").format(month=tr(MONTHS[int(number) - 1]), year=year)


def name_of(metric: str) -> str:
    return tr(LABELS[metric][0])


def value_of(metric: str, value: float | None) -> str:
    return textfmt.unit(value, LABELS[metric][1])


# --- today ----------------------------------------------------------------------------------------


def today_text(found: Sequence[Today]) -> str:
    """One sentence for the day."""
    if not found:
        return tr("Ainda não há medições de hoje para comparar com as semanas anteriores.")
    odd = [t for t in found if t.odd]
    if not odd:
        return tr("Hoje está tudo como de costume.")
    parts = []
    for each in odd:
        text = (tr("{name} melhor: {value}, contra {usual} de costume") if each.better
                else tr("{name} pior: {value}, contra {usual} de costume"))  # fmt: skip
        parts.append(text.format(name=name_of(each.metric), value=value_of(each.metric, each.value),
                                 usual=value_of(each.metric, each.usual)))  # fmt: skip
    return tr("Hoje saiu do normal. {what}.").format(what="; ".join(parts))


# --- the changes ----------------------------------------------------------------------------------


def change_text(change: Change, now: date | None = None) -> tuple[str, str]:
    now = now or datetime_today()
    title = (tr("{name} melhorou") if change.better else tr("{name} piorou")).format(
        name=name_of(change.metric))  # fmt: skip
    ago = (now - change.since).days
    when = trn("há {n} dia", "há {n} dias", ago).format(n=ago)
    text = tr("De {before} para {after}, desde {day} ({when}).").format(
        before=value_of(change.metric, change.before), after=value_of(change.metric, change.after),
        day=textfmt.day(change.since), when=when,
    )  # fmt: skip
    if not change.sure:
        text += " " + tr("Ainda pode ser acaso: mais alguns dias confirmam.")
    return title, text


def datetime_today() -> date:
    return datetime.now().astimezone().date()


def near_events(change: Change, events: Sequence[Milestone]) -> list[Milestone]:
    return [e for e in events
            if abs(parse_utc(e.at).astimezone().date() - change.since) <= NEAR]  # fmt: skip


def _line(t: Tokens, change: Change, events: Sequence[Milestone]) -> QWidget:
    holder = QWidget()
    picture = QLabel()
    up = change.diff > 0
    picture.setPixmap(icons.pixmap("arrow-up" if up else "arrow-down",
                                   t.ok if change.better else t.error, 20))  # fmt: skip
    picture.setFixedWidth(24)
    title, text = change_text(change)
    words = column(label(title, "strong"), label(text, "muted"), spacing=2)
    for event in near_events(change, events):
        words.addWidget(label(tr("Na mesma época: {title}.").format(title=event.title), "small"))
    line = row(picture, spacing=10)
    line.setAlignment(picture, Qt.AlignmentFlag.AlignTop)
    line.addLayout(words, 1)
    holder.setLayout(line)
    return holder


def changes_card(ctx: AppContext, news: News, events: Sequence[Milestone]) -> Card:
    card = Card(margins=(22, 18, 22, 18))
    card.add(label(tr("Mudanças que ficaram"), "h3"))
    if not news.changes:
        card.add(label(tr(
            "Nenhuma: de um dia para o outro tudo varia, e nada saiu do lugar para ficar. São "
            "precisos pelo menos 4 dias antes e 4 depois para o app perceber."
        ), "muted"))  # fmt: skip
        return card
    for index, change in enumerate(news.changes):
        if index:
            card.add(hline())
        card.add(_line(ctx.tokens, change, events))
    return card


# --- the month ------------------------------------------------------------------------------------


def month_lines(news: News) -> list[str]:
    month = news.month
    if month is None:
        return []
    lines = [textfmt.runs_and_days(month.runs, month.days) + "."]
    if month.best is not None and month.worst is not None and month.best[0] != month.worst[0]:
        lines.append(tr("Melhor dia: {best}, com {a} de download. Pior: {worst}, com {b}.").format(
            best=textfmt.day(month.best[0]), a=textfmt.mbps(month.best[1]),
            worst=textfmt.day(month.worst[0]), b=textfmt.mbps(month.worst[1]),
        ))  # fmt: skip
    if news.watched_s > 0:
        lines.append(
            trn("A operadora caiu {n} vez, {time} no total.",
                "A operadora caiu {n} vezes, {time} no total.", news.outages)
            .format(n=news.outages, time=textfmt.seconds(news.down_s)) if news.outages
            else tr("Nenhuma queda da operadora enquanto o vigia olhava.")
        )  # fmt: skip
    return lines


def against(metric: str, value: float, before: float | None) -> tuple[str, bool | None]:
    """``12% a mais que no mês anterior`` and whether that is good."""
    if before is None:
        return "", None
    if before == 0 or abs(value - before) / abs(before) < 0.03:
        return tr("igual ao mês anterior"), None
    share = textfmt.pct(100 * abs(value - before) / abs(before), 0)
    more = value > before
    text = tr("{share} a mais que no mês anterior") if more else tr(
        "{share} a menos que no mês anterior")  # fmt: skip
    return text.format(share=share), more == (metric in HIGHER_IS_BETTER)


def month_text(side: Side, news: News) -> str:
    """To paste in a message."""
    if news.month is None:
        return ""
    lines = [tr("{name} em {month}").format(name=side.name, month=month_name(news.month.month))]
    for metric, value in news.month.values:
        note, _ = against(metric, value, news.month.was(metric))
        text = f"- {name_of(metric)}: {value_of(metric, value)}"
        lines.append(f"{text} ({note})" if note else text)
    return "\n".join(lines + month_lines(news))


def month_card(ctx: AppContext, page: Page, side: Side, news: News,
               chosen: Callable[[str], None]) -> Card:  # fmt: skip
    t = ctx.tokens
    card = Card(margins=(22, 18, 22, 18))
    combo = Combo()
    combo.setAccessibleName(tr("Mês"))
    for month in news.months:
        name = month_name(month)
        combo.addItem(name[:1].upper() + name[1:], month)
    assert news.month is not None  # noqa: S101 - whoever draws it looked
    combo.setCurrentIndex(max(0, combo.findData(news.month.month)))
    combo.activated.connect(lambda i: chosen(str(combo.itemData(i))))

    def copy() -> None:
        QGuiApplication.clipboard().setText(month_text(side, news))
        ctx.say(tr("Resumo copiado: cole onde quiser."))

    card.add(row(label(tr("Resumo do mês"), "h3", wrap=False), None, combo,
                 button(tr("Copiar"), icon_name="copy", tokens=t, on_click=copy)))  # fmt: skip
    tiles: list[QWidget] = []
    for metric, value in news.month.values:
        note, good = against(metric, value, news.month.was(metric))
        tile = Card(role="quiet", margins=(14, 12, 14, 12))
        tile.body.setSpacing(2)
        tile.add(label(name_of(metric), "label", wrap=False))
        tile.add(tabular(label(value_of(metric, value), "number", wrap=False)))
        words = label(note, "small")
        if good is not None:
            words.setStyleSheet(f"color: {t.ok if good else t.error};")
        tile.add(words)
        tile.body.addStretch(1)
        tiles.append(tile)
    card.add(page.flow(tiles, most=5, spacing=10))
    card.add(label(" ".join(month_lines(news)), "muted"))
    return card


__all__ = ["change_text", "changes_card", "month_card", "month_name", "month_text", "near_events",
           "today_text"]  # fmt: skip
