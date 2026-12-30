"""Whether the cable holds the speed it can: from what each run found and from what the watch saw
between them (docs/metodologia.md, "Porta do cabo").

A gigabit port that goes to 100 Mbps lost one of the four pairs of wires: a cable that is worn or
badly crimped, a loose plug, a port with a bent pin. The ISP has nothing to do with it, and every
speed test from then on stops at 94 Mbps.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from ispbench import textfmt
from ispbench.domain import Medium, PortDrop, Run, WatchSpan
from ispbench.domain import flags as run_flags
from ispbench.domain.clock import parse_utc
from ispbench.i18n import N_, tr, trn

UNSEEN_S = 90.0
"""Two drops with less watched time than this between them are one: the computer was off."""


@dataclass(frozen=True, slots=True)
class Episode:
    start: datetime
    end: datetime | None
    """``None``: it is still so. From runs alone, when a run first found it well again."""
    before: float
    after: float
    """0: no contact for a moment."""
    runs: int = 0
    """Measured while it was like this."""
    drops: tuple[str, ...] = ()
    """The ids of what the watch wrote down; without any, only the runs saw it."""

    @property
    def seconds(self) -> float | None:
        return None if self.end is None else max(0.0, (self.end - self.start).total_seconds())


@dataclass(frozen=True, slots=True)
class Cable:
    best: float
    last: float
    """What the port said the last time anybody looked."""
    episodes: tuple[Episode, ...]
    """Newest first."""
    runs: int
    """Measured by the cable."""
    below: int
    """Of those, how many with the port slower than it can be."""

    @property
    def down(self) -> Episode | None:
        """The drop that is going on."""
        return next((e for e in self.episodes if e.end is None and e.after), None)

    @property
    def slowed(self) -> tuple[Episode, ...]:
        return tuple(e for e in self.episodes if e.after)

    @property
    def blinks(self) -> tuple[Episode, ...]:
        return tuple(e for e in self.episodes if not e.after)


def is_below(run: Run) -> bool:
    return run_flags.PORT_BELOW in run.flags or run_flags.PORT_SLOWED in run.flags


def _seen_by_the_watch(drops: Sequence[PortDrop], spans: Sequence[WatchSpan]) -> list[Episode]:
    """Oldest first. A drop cut by a restart of the computer is one drop."""
    watched = [(parse_utc(s.started_at), parse_utc(s.ended_at)) for s in spans]
    found: list[Episode] = []
    for drop in sorted(drops, key=lambda d: d.started_at):
        start = parse_utc(drop.started_at)
        end = None if drop.ended_at is None else parse_utc(drop.ended_at)
        last = found[-1] if found else None
        if last and last.end and last.after == drop.after_mbps > 0:
            between = sum(
                max(0.0, (min(b, start) - max(a, last.end)).total_seconds()) for a, b in watched
            )
            if between < UNSEEN_S:
                found[-1] = replace(last, end=end, drops=(*last.drops, drop.id))
                continue
        found.append(Episode(start, end, drop.before_mbps, drop.after_mbps, drops=(drop.id,)))
    return found


def cable(
    runs: Sequence[Run], drops: Sequence[PortDrop] = (), spans: Sequence[WatchSpan] = ()
) -> Cable | None:
    """``None`` for a connection never measured or watched by the cable."""
    wired = sorted(
        (r for r in runs if r.iface_kind is Medium.ETHERNET and r.link_mbps),
        key=lambda r: r.started_at,
    )
    if not wired and not drops:
        return None
    found = _seen_by_the_watch(drops, spans)
    going: Episode | None = None
    alone: list[Episode] = []
    speeds = [r.link_mbps or 0.0 for r in wired]
    best = max([*speeds, *(d.before_mbps for d in drops)])
    for run in wired:
        at = parse_utc(run.started_at)
        if not is_below(run):
            if going is not None:
                alone.append(replace(going, end=at))
                going = None
            continue
        inside = next(
            (
                i
                for i, e in enumerate(found)
                if e.after and e.start <= at and (e.end is None or at <= e.end)
            ),
            None,
        )
        if inside is not None:
            found[inside] = replace(found[inside], runs=found[inside].runs + 1)
        elif going is not None:
            going = replace(going, runs=going.runs + 1)
        else:
            after = run.link_mbps or 0.0
            if run_flags.PORT_SLOWED in run.flags:  # it started well and ended slower
                after = float(run.context.get("port_end_mbps") or min(after, 100.0))
            going = Episode(at, None, best, after, runs=1)
    if going is not None:
        alone.append(going)
    episodes = sorted([*found, *alone], key=lambda e: e.start, reverse=True)
    newest = episodes[0] if episodes else None
    last = speeds[-1] if speeds else best
    if newest is not None and (not wired or newest.start >= parse_utc(wired[-1].started_at)):
        last = newest.after if newest.end is None and newest.after else newest.before
    return Cable(best, last, tuple(episodes), len(wired), sum(is_below(r) for r in wired))


# --- in words ------------------------------------------------------------------------------------

STEPS = (
    N_("Aperte o conector nas duas pontas, no computador e no roteador: a trava precisa clicar."),
    N_("Troque o cabo por outro, de categoria 5e ou 6, e meça de novo."),
    N_("Teste outra porta do roteador."),
    N_(
        "Se o cabo foi crimpado em casa, refaça as pontas: o gigabit usa os quatro pares, e 100 "
        "Mbps funciona com dois."
    ),
)
"""From the quickest to try to the most work."""


def says(cable: Cable) -> tuple[str, str]:
    """A title and a sentence."""
    down = cable.down
    best = textfmt.link(cable.best)
    if down is not None:
        return (
            tr("O cabo está a {speed}").format(speed=textfmt.link(down.after)),
            tr(
                "Aqui ele já foi a {best}. Está assim desde {when}, e nenhum teste passa disso: o "
                "limite é o cabo, e não a operadora."
            ).format(best=best, when=textfmt.when(down.start.astimezone())),
        )
    if cable.slowed:
        n = len(cable.slowed)
        lowest = min(e.after for e in cable.slowed)
        return (
            trn("O cabo caiu para {speed} {n} vez", "O cabo caiu para {speed} {n} vezes", n).format(
                speed=textfmt.link(lowest), n=n
            ),
            tr(
                "Agora está a {best}. Se voltar a cair, o problema costuma ser o cabo, o conector "
                "ou a porta do roteador."
            ).format(best=best),
        )
    if cable.blinks:
        n = len(cable.blinks)
        return (
            trn("O cabo perdeu o contato {n} vez", "O cabo perdeu o contato {n} vezes", n).format(
                n=n
            ),
            tr(
                "Ele volta sozinho a {best}. Pode ser o roteador reiniciando, ou um conector "
                "frouxo."
            ).format(best=best),
        )
    return (
        tr("O cabo mantém {best}").format(best=best),
        trn(
            "Na única medição por cabo, a porta não caiu.",
            "Nas {n} medições por cabo, a porta nunca caiu.",
            cable.runs,
        ).format(n=textfmt.number(cable.runs, 0)),
    )


def episode_text(episode: Episode) -> str:
    if not episode.after:
        return tr("sem contato")
    return tr("{before} para {after}").format(
        before=textfmt.link(episode.before), after=textfmt.link(episode.after)
    )


__all__ = ["STEPS", "Cable", "Episode", "cable", "episode_text", "is_below", "says"]
