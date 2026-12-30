"""From a panel to its numbers (docs/plano/12, 12.3): which runs, which sides, what each chart
shows and what it all says. The only place where this is worked out."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from ispbench import textfmt
from ispbench.analysis.compare import (
    ALPHA,
    DEFAULT_METRICS,
    MIN_DAYS,
    Comparison,
    Outcome,
    judge,
    sample,
)
from ispbench.explore import fields, metrics
from ispbench.explore.board import (
    Board,
    Chart,
)
from ispbench.explore.even import even
from ispbench.explore.filters import describe
from ispbench.explore.maker import ChartAnswer, Maker, Samples
from ispbench.explore.sides import Choice, Chosen, choose, compare_sides
from ispbench.explore.table import LATER_S, Table
from ispbench.i18n import N_, language, tr, trn


@dataclass(frozen=True, slots=True)
class Notice:
    text: str
    action: str = ""
    """``ethernet``, ``wifi`` or ``even``: what one click would change."""


@dataclass(slots=True)
class Answer:
    board: Board
    table: Table
    total: int
    """Every run there is."""
    shown: int
    """The ones in the charts."""
    sides: list[Chosen]
    choices: list[Choice]
    media: dict[str, int]
    """How many runs by each connection, with the other filters: beside the switch at the top."""
    charts: list[ChartAnswer]
    headline: str = ""
    detail: str = ""
    notices: list[Notice] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    not_even: list[str] = field(default_factory=list)
    comparisons: list[Comparison] = field(default_factory=list)
    """The reference with each of the others, in the order of ``sides``."""
    medium: str = ""
    """The only connection in the conclusion, when the other had enough to say too."""
    questions: int = 0
    """How many metrics were compared: they share the 5%."""

    @property
    def reference(self) -> Chosen | None:
        return self.sides[0] if self.sides else None

    @property
    def trail(self) -> str:
        """Which filters were on and how many runs were left: goes with every picture and file."""
        words = [describe(f, self.table) for f in self.board.filters]
        count = tr("{n} de {total} medições").format(
            n=textfmt.number(self.shown, 0), total=textfmt.number(self.total, 0)
        )
        if len(self.sides) > 1 and self.board.even and self.left_out:
            words.append(tr("condições igualadas"))
        return " · ".join([*words, count])


# --- comparing ------------------------------------------------------------------------------------


def _headline(answer: Answer) -> tuple[str, str]:
    sides = answer.sides
    if not any(s.rows for s in sides):
        return "", ""
    if len(sides) < 2:
        return _alone(sides[0]), ""
    others = sides[1:]
    if len(others) == 1:
        text = answer.comparisons[0].summary(sides[0].name, others[0].name)
    else:
        text = _leaders(sides)
    fewest = min(s.days for s in sides)
    if fewest >= 14:
        level = tr("Confiança boa")
    elif fewest >= MIN_DAYS:
        level = tr("Confiança razoável")
    else:
        level = tr("Confiança baixa")
    hours = answer.board.even and "hour" not in answer.not_even
    detail = trn(
        "{level}: {n} dia do lado que tem menos",
        "{level}: {n} dias do lado que tem menos",
        fewest,
    ).format(level=level, n=fewest)
    if hours and not answer.not_even:
        detail += tr(", nas mesmas condições")
    return text, detail + "."


def _leaders(sides: Sequence[Chosen]) -> str:
    """Of three or more: who is ahead in what people ask for first, and whether it is by enough to
    be said."""
    parts = []
    for metric, text, tie in (
        ("download_mbps", N_("maior download: {name} ({value})"),
         N_("download: empate entre {a} e {b}")),
        ("latency_ms", N_("menor latência: {name} ({value})"),
         N_("latência: empate entre {a} e {b}")),
    ):  # fmt: skip
        about = metrics.named(metric)
        known = [(found, s) for s in sides if (found := sample(s.points(metric))).days]
        if len(known) < 2:
            continue
        known.sort(key=lambda pair: pair[0].value or 0.0, reverse=about.higher_is_better)
        (best, first), (next_, second) = known[:2]
        result = judge(metric, next_, best, ALPHA / 2)
        if result.outcome is Outcome.FEW_DATA:
            return tr(
                "Ainda é cedo para concluir: são precisos pelo menos {n} dias com medições de cada "
                "lado."
            ).format(n=MIN_DAYS)
        ahead = result.outcome is Outcome.B_BETTER
        value = textfmt.unit(best.value, about.unit)
        parts.append(
            tr(text).format(name=first.name, value=value)
            if ahead
            else tr(tie).format(a=first.name, b=second.name)
        )
    return textfmt.sentence("; ".join(parts)) if parts else ""


def _alone(side: Chosen) -> str:
    """One side has nothing to be compared with: the numbers people ask for first."""
    parts = []
    for metric, text in (
        ("download_mbps", N_("download de {value}")),
        ("latency_ms", N_("latência de {value}")),
        ("loss_pct", N_("perda de {value}")),
    ):
        value = sample(side.points(metric)).value
        if value is not None:
            parts.append(tr(text).format(value=textfmt.unit(value, metrics.named(metric).unit)))
    if not parts:
        return ""
    share = sample(side.points("plan_down_pct")).value
    if share is not None:
        parts[0] += tr(" ({pct} do plano)").format(pct=textfmt.pct(share, 0))
    listed = ", ".join(parts[:-1]) + tr(" e ") + parts[-1] if len(parts) > 1 else parts[0]
    return tr("No normal: {what}.").format(what=listed)


def _notices(answer: Answer, before: Sequence[Sequence[int]]) -> list[Notice]:
    """What to know before believing the conclusion."""
    found: list[Notice] = []
    sides = answer.sides
    if len(sides) < 2 or not all(before):
        return found
    media = answer.table.column("medium")
    links = [{media[i] for i in rows} - {None, "cellular"} for rows in before]
    used = [{media[i] for i in s.rows} - {None, "cellular"} for s in sides]
    homes = {frozenset(answer.table.items[i].run.scenario_id for i in rows) for rows in before}
    apart = answer.board.split in ("medium", "connection", "standard", "band") or (
        len(homes) == 1 and answer.board.split == "source"
    )
    if not apart and all(links) and len(set().union(*used)) > 1:
        mixed = any(len(u) > 1 for u in used)
        text = (
            tr(
                "Estes lados juntam medições por cabo e por Wi-Fi. A diferença pode vir de quantas "
                "cada um tem."
            )
            if mixed
            else tr(
                "Um lado foi medido por cabo e o outro por Wi-Fi. A diferença pode vir do Wi-Fi, e "
                "não do que você quer comparar."
            )
            if len(sides) == 2
            else tr(
                "Alguns lados foram medidos por cabo e outros por Wi-Fi. A diferença pode vir do "
                "Wi-Fi, e não do que você quer comparar."
            )
        )
        found.append(
            Notice(
                text,
                next((m for m in ("ethernet", "wifi") if sum(m in x for x in links) > 1), ""),
            )
        )
    if answer.medium == "ethernet":
        text = tr("A conclusão é só do cabo. Escolha Só Wi-Fi para ver como ficou por ele.")
        found.append(Notice(text, "wifi"))
    elif answer.medium == "wifi":
        text = tr("A conclusão é só do Wi-Fi. Escolha Só cabo para ver como ficou por ele.")
        found.append(Notice(text, "ethernet"))
    for result in answer.comparisons:
        if result.period_warning and not answer.board.even:
            found.append(Notice(result.period_warning, "even"))
        elif result.period_warning:
            found.append(Notice(result.period_warning))
        if result.method_warning:
            found.append(Notice(result.method_warning, "" if answer.board.even else "even"))
        if found:
            break  # said once is enough
    if answer.board.split in fields.HIDDEN | {"scenario"}:
        return found
    scenarios = {frozenset(answer.table.items[i].run.scenario_id for i in s.rows) for s in sides}
    if len(scenarios) > 1 and answer.board.split not in ("isp", "plan", "tech", "place"):
        found.append(
            Notice(
                tr(
                    "Os lados não têm medições dos mesmos cenários. A diferença pode vir do plano "
                    "ou do lugar: escolha um cenário só, se puder."
                )
            )
        )
    elif answer.board.split != "room" and "|" not in "".join(s.key for s in sides):
        rooms = [{answer.table.items[i].run.room for i in s.rows} - {None} for s in sides]
        if all(rooms) and any(r != rooms[0] for r in rooms):
            found.append(
                Notice(
                    tr(
                        "Os lados não foram medidos nos mesmos cômodos. A diferença pode vir do "
                        "lugar."
                    )
                )
            )
    return found


# --- all together ---------------------------------------------------------------------------------


MOST_KEPT = 12
"""Selections remembered: going back to the last filter, or changing only a chart, is at once."""


def answer(
    table: Table, board: Board, *, samples: Samples | None = None, now: datetime | None = None
) -> Answer:
    moment = now or datetime.now().astimezone()
    found = replace(_selected(table, board, moment), board=board, charts=[])
    maker = Maker(
        table, board, found.sides, found.comparisons, found.questions, samples=samples, now=moment
    )
    found.charts = [maker.chart(view) for view in board.views]
    return found


def _selected(table: Table, board: Board, now: datetime) -> Answer:
    """The sides, the conclusion and the warnings: all that does not depend on how each chart is
    drawn."""
    asked_for = next(
        (v.metrics for v in board.views if v.chart is Chart.DIFFERENCE and v.metrics), ()
    )
    key = (
        board.filters, board.split, board.picked, board.sides, tuple(sorted(board.names.items())),
        tuple(sorted(board.colors.items())), board.reference, board.even, asked_for,
        language(), int(now.timestamp() // LATER_S),
    )  # fmt: skip
    kept = table.kept.pop(key, None)
    if kept is None:
        kept = _select(table, board, asked_for)
        while len(table.kept) >= MOST_KEPT:
            table.kept.pop(next(iter(table.kept)))
    table.kept[key] = kept
    assert isinstance(kept, Answer)  # noqa: S101 - for the type checker
    return kept


def _select(table: Table, board: Board, asked_for: Sequence[str]) -> Answer:
    sides, choices = choose(table, board)
    before = [s.rows for s in sides]
    found = Answer(
        board=board,
        table=table,
        total=table.size,
        shown=len({i for rows in before for i in rows}),
        sides=sides,
        choices=choices,
        media=dict(table.counts("medium", board.filters)),
        charts=[],
    )
    found.media[""] = sum(table.mask(f for f in board.filters if f.field != "medium"))
    filled = [s for s in sides if s.rows]
    if len(filled) < 2:
        found.headline, found.detail = _headline(found)
        return found
    found.sides = filled
    if board.even:
        evened = even(table, [s.rows for s in filled], "" if board.sides else board.split)
        effects: dict[str, list[float]] = {}
        for side, rows in zip(filled, evened.sides, strict=True):
            side.rows = rows
            if evened.same_hours:
                side.peers, side.effects = filled, effects
        found.left_out, found.not_even = evened.left_out, evened.not_done
        found.medium = evened.medium
        found.shown = len({i for s in filled for i in s.rows})
    found.comparisons, found.questions = compare_sides(filled, asked_for or DEFAULT_METRICS)
    found.headline, found.detail = _headline(found)
    found.notices = _notices(found, [s for s in before if s])
    return found


__all__ = ["Answer", "Notice", "answer"]
