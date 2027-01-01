"""From a panel to its numbers (docs/plano/12, 12.3): which runs, which sides, what each chart
shows and what it all says. The only place where this is worked out."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from ispbench import textfmt
from ispbench.analysis.cable import is_below
from ispbench.analysis.compare import (
    ALPHA,
    DEFAULT_METRICS,
    MIN_DAYS,
    Comparison,
    Outcome,
    judge,
    listed,
    lowered,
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
    """``ethernet``, ``wifi``, ``even`` or ``port``: what one click would change."""


KEY = ("latency_ms", "download_mbps", "upload_mbps", "stability")
"""What people ask for first, in the order of the main charts."""


@dataclass(frozen=True, slots=True)
class Leader:
    """Who is ahead in one of the four main numbers, and whether it is by enough to be said."""

    metric: str
    name: str
    side: int
    value: float
    """Of the one ahead, or of the only one."""
    second: str = ""
    second_value: float | None = None
    outcome: Outcome | None = None
    """``B_BETTER``: ahead; ``None``: there is nobody else."""
    last: str = ""
    """Of three or more: the one behind the best for sure, when it is the worst of all."""
    last_value: float | None = None

    @property
    def ahead(self) -> bool:
        return self.outcome is Outcome.B_BETTER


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
    leaders: list[Leader] = field(default_factory=list)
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
    sides = [s for s in answer.sides if s.rows]  # a line may have nothing with these filters
    if not sides:
        return "", ""
    if len(sides) < 2:
        return _alone(sides[0]), ""
    others = sides[1:]
    if len(others) == 1:
        text = answer.comparisons[0].summary(sides[0].name, others[0].name)
    else:
        text = _said(answer.leaders)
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


def _leaders(sides: Sequence[Chosen], comparisons: Sequence[Comparison]) -> list[Leader]:
    """Of each of the main numbers: the best, and whether the next one is really behind. With two
    sides, what the comparison of everything already said."""
    found = []
    for metric in KEY:
        about = metrics.named(metric)
        known = [(each, s) for s in sides if (each := sample(s.points(metric), metric)).days]
        if not known:
            continue
        known.sort(key=lambda pair: pair[0].value or 0.0, reverse=about.higher_is_better)
        best, first = known[0]
        if len(known) == 1:
            found.append(Leader(metric, first.name, first.place, best.value or 0.0))
            continue
        next_, second = known[1]
        told = next((m for m in comparisons[0].metrics if m.metric == metric), None) if (
            len(comparisons) == 1
        ) else None  # fmt: skip
        outcome = told.outcome if told else judge(metric, next_, best, ALPHA / len(KEY)).outcome
        if outcome in (Outcome.A_BETTER, Outcome.B_BETTER):
            outcome = Outcome.B_BETTER  # whichever side it is, the best is the one ahead
        worst, slowest = known[-1]
        behind = (
            len(known) > 2
            and judge(metric, worst, best, ALPHA / len(KEY)).outcome is Outcome.B_BETTER
        )
        found.append(
            Leader(metric, first.name, first.place, best.value or 0.0, second.name, next_.value,
                   outcome, slowest.name if behind else "", worst.value if behind else None)
        )  # fmt: skip
    return found


def _said(leaders: Sequence[Leader]) -> str:
    """The leaders of three sides or more, in a sentence."""
    if leaders and all(one.outcome is Outcome.FEW_DATA for one in leaders):
        return tr(
            "Ainda é cedo para concluir: são precisos pelo menos {n} dias com medições de cada "
            "lado."
        ).format(n=MIN_DAYS)
    texts = {
        "latency_ms": N_("menor latência: {name} ({value})"),
        "download_mbps": N_("maior download: {name} ({value})"),
        "upload_mbps": N_("maior upload: {name} ({value})"),
        "stability": N_("mais estável: {name} ({value})"),
    }
    parts = [
        tr(texts[one.metric]).format(
            name=one.name, value=textfmt.unit(one.value, metrics.named(one.metric).unit)
        )
        for one in leaders
        if one.ahead
    ]
    behind: dict[str, list[str]] = {}
    for one in leaders:
        if one.last:
            behind.setdefault(one.last, []).append(lowered(metrics.named(one.metric).title))
    parts += [
        tr("{name} fica atrás em {what}").format(name=name, what=listed(found))
        for name, found in behind.items()
    ]
    if not parts:
        return tr("Nenhum se destaca: as diferenças cabem na margem de erro.") if leaders else ""
    return textfmt.sentence("; ".join(parts))


def _alone(side: Chosen) -> str:
    """One side has nothing to be compared with: the numbers people ask for first."""
    parts = []
    for metric, text in (
        ("download_mbps", N_("download de {value}")),
        ("latency_ms", N_("latência de {value}")),
        ("loss_pct", N_("perda de {value}")),
    ):
        value = sample(side.points(metric), metric).value
        if value is not None:
            parts.append(tr(text).format(value=textfmt.unit(value, metrics.named(metric).unit)))
    if not parts:
        return ""
    share = sample(side.points("plan_down_pct"), "plan_down_pct").value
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
                "Algumas linhas foram medidas por cabo e outras por Wi-Fi. A diferença pode vir do "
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
    if answer.board.split in ("scenario", "isp", "source") and answer.board.medium != "ethernet":
        found += _other_rooms(answer)
    if answer.board.split in fields.HIDDEN | {"scenario"}:
        return found
    scenarios = {frozenset(answer.table.items[i].run.scenario_id for i in s.rows) for s in sides}
    if len(scenarios) > 1 and answer.board.split not in ("isp", "plan", "tech", "place"):
        found.append(
            Notice(
                tr(
                    "As linhas não têm medições dos mesmos cenários. A diferença pode vir do plano "
                    "ou do lugar: escolha um cenário só, se puder."
                )
            )
        )
    elif answer.board.split != "room" and "|" not in "".join(s.key for s in sides):
        where = answer.table.groups("room")
        rooms = [{where[i] for i in s.rows} - {None} for s in sides]
        if all(rooms) and any(r != rooms[0] for r in rooms):
            found.append(
                Notice(
                    tr(
                        "As linhas não foram medidas nos mesmos cômodos. A diferença pode vir do "
                        "lugar."
                    )
                )
            )
    return found


def _other_rooms(answer: Answer) -> list[Notice]:
    """One ISP by the Wi-Fi of the kitchen and the other by the one of the living room: what is
    compared is the walls."""
    column = answer.table.groups("room")
    rooms = [{str(column[i]) for i in side.rows if column[i]} for side in answer.sides]
    known = [r for r in rooms if r]
    if len(known) < 2 or all(r == known[0] for r in known):
        return []
    shared = set.intersection(*known)
    text = tr(
        "O Wi-Fi destas linhas não foi medido nos mesmos cômodos, e a distância até o roteador "
        "muda tudo."
    )
    more = (
        tr("Escolha um cômodo que todas têm: {rooms}.").format(rooms=listed(sorted(shared)))
        if shared
        else tr("Meça todas no mesmo cômodo, ou compare só pelo cabo.")
    )
    return [Notice(f"{text} {more}")]


def _slow_ports(answer: Answer) -> list[Notice]:
    """Runs by a cable that had dropped its speed say nothing of the ISP."""
    items = answer.table.items
    slow = [
        (side, n)
        for side in answer.sides
        if side.key != "port" and (n := sum(is_below(items[i].run) for i in side.rows))
    ]
    if not slow or answer.board.split == "port":
        return []
    count = sum(n for _, n in slow)
    names = ", ".join(side.name for side, _ in slow)
    text = trn(
        "{n} medição foi feita com a porta do cabo mais lenta que o normal ({names}): o limite "
        "era o cabo, e não a operadora.",
        "{n} medições foram feitas com a porta do cabo mais lenta que o normal ({names}): o "
        "limite era o cabo, e não a operadora.",
        count,
    ).format(n=count, names=names)
    return [Notice(text, "port")]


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
        found.leaders = _leaders(filled, ())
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
    found.leaders = _leaders(filled, found.comparisons)
    found.headline, found.detail = _headline(found)
    found.notices = _slow_ports(found) + _notices(found, [s for s in before if s])
    return found


__all__ = ["KEY", "Answer", "Leader", "Notice", "answer"]
