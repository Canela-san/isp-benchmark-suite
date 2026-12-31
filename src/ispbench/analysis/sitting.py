"""A game or a meeting, second by second: when it stumbled, for how long, and because of what
(docs/metodologia.md, "Vou jogar e vou entrar numa reunião").

One probe a second goes to the router and to two places of the internet. Together they tell which
stretch of the way got stuck: when the router takes long too, it is the home; when only one of the
two places does, it is that place; and when both do and the router does not, it is the ISP.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from ispbench import textfmt
from ispbench.analysis.verdicts import Level
from ispbench.i18n import N_, tr, trn


class Kind(StrEnum):
    GAME = "game"
    MEETING = "meeting"


KIND_TEXT = {Kind.GAME: N_("Jogo"), Kind.MEETING: N_("Reunião")}
FELT_MS = {Kind.GAME: 40.0, Kind.MEETING: 120.0}
"""How much above the usual a second has to be to be felt: a call has a buffer, a game does not."""
JOIN_S = 3.0
"""Two bad moments closer than this are the same one."""
HOME_MS = 25.0
"""What the router takes above its usual when the trouble is in the home."""
WEAK_DBM = -75.0
BUSY_MBPS = 15.0
"""Traffic of this computer that fills the line of many homes."""
WARM_S = 15
"""Seconds to know what is usual."""


class Why(StrEnum):
    WEAK = "weak"
    HOME = "home"
    BUSY = "busy"
    ISP = "isp"
    FAR = "far"
    """Only the server of the game or of the call."""
    AWAY = "away"
    """The computer was off the network."""


WHY_TEXT = {
    Why.WEAK: N_("O sinal do Wi-Fi estava fraco ({signal}): chegue mais perto do roteador."),
    Why.HOME: N_("O roteador também demorou: o problema foi dentro de casa, no Wi-Fi ou no cabo."),
    Why.BUSY: N_("Este computador baixava ou enviava {mbps} nessa hora."),
    Why.ISP: N_("O roteador respondia bem: o problema foi da operadora para fora."),
    Why.FAR: N_("Só o servidor demorou, e o resto da internet estava bem."),
    Why.AWAY: N_("O computador saiu da rede."),
}


@dataclass(frozen=True, slots=True)
class Moment:
    """One second. ``None`` where there was no answer."""

    at: float
    """Seconds since the start."""
    router: float | None
    server: float | None
    other: float | None
    signal: float | None = None
    mbps: float = 0.0
    """Of this computer, both ways."""
    connected: bool = True


@dataclass(frozen=True, slots=True)
class Stumble:
    start: float
    end: float
    lost: int
    """Seconds without any answer."""
    peak_ms: float | None
    why: Why
    signal: float | None = None
    mbps: float = 0.0

    @property
    def seconds(self) -> float:
        return self.end - self.start + 1

    @property
    def text(self) -> str:
        """What happened, without the hour."""
        long = textfmt.seconds(self.seconds)
        if self.lost and self.lost >= self.seconds - 0.5:
            head = tr("Ficou {time} sem resposta.").format(time=long)
        elif self.lost:
            head = tr("Travou por {time}, com {lost} sem resposta.").format(
                time=long, lost=textfmt.seconds(self.lost))  # fmt: skip
        else:
            head = tr("A latência subiu até {peak}, por {time}.").format(
                peak=textfmt.ms(self.peak_ms), time=long)  # fmt: skip
        reason = tr(WHY_TEXT[self.why]).format(
            signal=f"{textfmt.number(self.signal, 0)} dBm", mbps=textfmt.mbps(self.mbps)
        )
        return f"{head} {reason}"


def _usual(values: Sequence[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return statistics.median(known) if known else None


class Usual:
    """What is normal here, from what was seen so far."""

    def __init__(self, moments: Sequence[Moment]) -> None:
        self.server = _usual([m.server for m in moments])
        self.router = _usual([m.router for m in moments])
        self.other = _usual([m.other for m in moments])


def is_bad(moment: Moment, usual: Usual, kind: Kind) -> bool:
    if moment.server is None:
        return True
    base = usual.server or 0.0
    return moment.server > base + max(FELT_MS[kind], 0.5 * base)


def _why(bad: Sequence[Moment], usual: Usual, kind: Kind) -> tuple[Why, float | None, float]:
    signals = [m.signal for m in bad if m.signal is not None]
    signal = min(signals, default=None)
    mbps = max(m.mbps for m in bad)
    if sum(not m.connected for m in bad) * 2 > len(bad):
        return Why.AWAY, signal, mbps
    asked = usual.router is not None
    late = sum(
        m.router is None or m.router > (usual.router or 0.0) + HOME_MS for m in bad
    ) if asked else 0  # fmt: skip
    home = late * 2 >= len(bad)
    if home and signal is not None and signal <= WEAK_DBM:
        return Why.WEAK, signal, mbps
    if mbps >= BUSY_MBPS:
        return Why.BUSY, signal, mbps
    if home and asked:
        return Why.HOME, signal, mbps
    margin = max(FELT_MS[kind], 0.5 * (usual.other or 0.0))
    fine = sum(m.other is not None and m.other <= (usual.other or 0.0) + margin for m in bad)
    return (Why.FAR if fine * 2 > len(bad) else Why.ISP), signal, mbps


def stumbles(moments: Sequence[Moment], kind: Kind) -> list[Stumble]:
    """Each time it got stuck, in order. The first seconds only say what is usual."""
    if len(moments) < WARM_S:
        return []
    usual = Usual(moments)
    groups: list[list[Moment]] = []
    for moment in moments:
        if not is_bad(moment, usual, kind):
            continue
        if groups and moment.at - groups[-1][-1].at <= JOIN_S:
            groups[-1].append(moment)
        else:
            groups.append([moment])
    found = []
    for bad in groups:
        lost = sum(m.server is None for m in bad)
        # A single second late, or a single packet lost, goes by without anyone noticing.
        if len(bad) == 1 and lost == 0 and (bad[0].server or 0) < 3 * (usual.server or 1) + 100:
            continue
        if len(bad) == 1 and lost == 1 and bad[0].other is not None:
            continue
        why, signal, mbps = _why(bad, usual, kind)
        peak = max((m.server for m in bad if m.server is not None), default=None)
        found.append(Stumble(bad[0].at, bad[-1].at, lost, peak, why, signal, mbps))
    return found


# --- the whole of it ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Summary:
    seconds: float
    latency_ms: float | None
    worst_ms: float | None
    """5% of the seconds were above this."""
    jitter_ms: float | None
    lost_pct: float
    stuck_s: float
    stumbles: tuple[Stumble, ...] = ()

    @property
    def level(self) -> Level:
        """By the share of the time it was stuck, and by how often it interrupted."""
        if self.seconds <= 0:
            return Level.GOOD
        share = 100 * self.stuck_s / self.seconds
        hourly = len(self.stumbles) * 3600 / max(self.seconds, 900.0)
        steps = ((0.1, 1.0, Level.GREAT), (0.5, 4.0, Level.GOOD), (2.0, 12.0, Level.FAIR))
        return next((lv for s, h, lv in steps if share <= s and hourly <= h), Level.POOR)

    @property
    def main_reason(self) -> Why | None:
        """The one that took the most time."""
        times: dict[Why, float] = {}
        for each in self.stumbles:
            times[each.why] = times.get(each.why, 0.0) + each.seconds
        return max(times, key=lambda w: times[w], default=None)

    @property
    def text(self) -> str:
        if not self.stumbles:
            return tr("Nenhuma travada em {time}.").format(time=textfmt.seconds(self.seconds))
        return trn("{n} travada em {time}, {stuck} no total.",
                   "{n} travadas em {time}, {stuck} no total.", len(self.stumbles)).format(
            n=len(self.stumbles), time=textfmt.seconds(self.seconds),
            stuck=textfmt.seconds(self.stuck_s))  # fmt: skip


def summary(moments: Sequence[Moment], kind: Kind) -> Summary:
    times = [m.server for m in moments if m.server is not None]
    ordered = sorted(times)
    pairs = [
        abs(b.server - a.server)
        for a, b in zip(moments, moments[1:], strict=False)  # noqa: RUF007 - hot
        if a.server is not None and b.server is not None
    ]
    found = stumbles(moments, kind)
    return Summary(
        seconds=moments[-1].at - moments[0].at + 1 if moments else 0.0,
        latency_ms=round(statistics.median(times), 1) if times else None,
        worst_ms=ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None,
        jitter_ms=round(statistics.fmean(pairs), 1) if pairs else None,
        lost_pct=100 * (len(moments) - len(times)) / len(moments) if moments else 0.0,
        stuck_s=sum(s.seconds for s in found),
        stumbles=tuple(found),
    )


# --- to keep --------------------------------------------------------------------------------------

MOST_POINTS = 720
"""Of the line that is kept: hours of a game fit in a few kilobytes."""


def _top(values: Sequence[float | None]) -> float | None:
    """The worst of a stretch; nothing when an answer is missing in it."""
    known = [v for v in values if v is not None]
    return round(max(known), 1) if known and len(known) == len(values) else None


def packed(moments: Sequence[Moment], kind: Kind, server: str) -> dict[str, Any]:
    whole = summary(moments, kind)
    step = max(1, math.ceil(len(moments) / MOST_POINTS))
    line = []
    for start in range(0, len(moments), step):
        part = moments[start : start + step]
        line.append([round(part[0].at), _top([m.server for m in part]),
                     _top([m.router for m in part])])  # fmt: skip
    return {
        "server": server, "seconds": round(whole.seconds), "latency_ms": whole.latency_ms,
        "worst_ms": whole.worst_ms, "jitter_ms": whole.jitter_ms,
        "lost_pct": round(whole.lost_pct, 2), "step_s": step, "line": line,
        "stumbles": [
            [round(s.start), round(s.end), s.lost, s.peak_ms, str(s.why), s.signal,
             round(s.mbps, 1)]
            for s in whole.stumbles
        ],
    }  # fmt: skip


def unpacked(data: Mapping[str, Any]) -> Summary:
    """What was kept. Raises ``ValueError`` for what this app did not write."""
    try:
        found = tuple(
            Stumble(float(a), float(b), int(lost), peak, Why(why), signal, float(mbps))
            for a, b, lost, peak, why, signal, mbps in data.get("stumbles", ())
        )
        return Summary(
            float(data.get("seconds", 0)), data.get("latency_ms"), data.get("worst_ms"),
            data.get("jitter_ms"), float(data.get("lost_pct", 0)),
            sum(s.seconds for s in found), found,
        )  # fmt: skip
    except (TypeError, KeyError) as exc:
        raise ValueError(str(exc)) from exc


__all__ = ["KIND_TEXT", "WARM_S", "Kind", "Moment", "Stumble", "Summary", "Usual", "Why", "is_bad",
           "packed", "stumbles", "summary", "unpacked"]  # fmt: skip
