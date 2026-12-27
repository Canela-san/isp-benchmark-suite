"""Is the DNS in use holding this connection back, and is it worth changing?

One rule for the whole app: the notice on the screens, the guided diagnosis and the tool that
compares servers all ask ``worth_changing``, so they never contradict each other. The limits are
explained in docs/metodologia.md ("Aviso do DNS").
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from ispbench import textfmt
from ispbench.analysis.metrics import RunMetrics
from ispbench.i18n import tr

KNOWN_MS = 20.0
"""On the names everybody uses. Under this, nobody feels the difference."""
NEW_MS = 50.0
"""On the names few people use, which are asked less often."""
LOST_PCT = 25.0
"""Points more of unanswered questions: each one is a wait of seconds. With ten names in a run, it
takes three more than the other server, which a stray lost packet does not reach."""


def worth_changing(known: float | None, new: float | None, lost: float | None) -> bool:
    """Each number is how far the DNS in use is behind the other one: milliseconds on known names
    and on rarely visited ones, and points of questions left without an answer. What the other
    server is clearly worse at cancels what it is better at."""
    gaps = ((known, KNOWN_MS), (new, NEW_MS), (lost, LOST_PCT))
    if any(gap is not None and gap <= -limit for gap, limit in gaps):
        return False
    return any(gap is not None and gap >= limit for gap, limit in gaps)


class Problem(StrEnum):
    SILENT = "silent"
    """It answers nothing at all."""
    KNOWN = "known"
    """Slow even for the names it should know by heart."""
    NEW = "new"
    """Fast for those, slow for the sites few people open."""
    LOST = "lost"
    """Fast when it answers, but it leaves too many questions without an answer."""


@dataclass(frozen=True, slots=True)
class DnsAdvice:
    """The DNS in use is behind the public one, and by how much. Medians of the runs."""

    runs: int
    known_ms: float | None
    public_known_ms: float | None
    new_ms: float | None
    public_new_ms: float | None
    lost_pct: float | None
    """Of the questions about rarely visited sites."""
    public_lost_pct: float | None

    @property
    def problem(self) -> Problem:
        if self.known_ms is None and self.new_ms is None:
            return Problem.SILENT
        known = _gap(self.known_ms, self.public_known_ms)
        if known is not None and known >= KNOWN_MS:
            return Problem.KNOWN
        new = _gap(self.new_ms, self.public_new_ms)
        return Problem.NEW if new is not None and new >= NEW_MS else Problem.LOST

    @property
    def sides(self) -> tuple[tuple[float, str], tuple[float, str]]:
        """What to show of the DNS in use and of the public one: the number that tells them apart,
        and how it reads."""
        match self.problem:
            case Problem.KNOWN:
                mine, public = self.known_ms, self.public_known_ms
            case Problem.NEW:
                mine, public = self.new_ms, self.public_new_ms
            case _:
                lost, other = self.lost_pct or 0.0, self.public_lost_pct or 0.0
                return (lost, textfmt.pct(lost, 0)), (other, textfmt.pct(other, 0))
        return (mine or 0.0, textfmt.ms(mine)), (public or 0.0, textfmt.ms(public))

    @property
    def title(self) -> str:
        return {
            Problem.SILENT: tr("O DNS em uso não está respondendo"),
            Problem.KNOWN: tr("O DNS está atrasando a abertura dos sites"),
            Problem.NEW: tr("O DNS demora para achar sites menos visitados"),
            Problem.LOST: tr("O DNS deixa sites menos visitados sem resposta"),
        }[self.problem]

    @property
    def text(self) -> str:
        problem = self.problem
        text = {
            Problem.SILENT: tr(
                "O que este computador usa não respondeu {mine} das perguntas; o da Cloudflare, "
                "{public}."
            ),
            Problem.KNOWN: tr("O que este computador usa leva {mine}; o da Cloudflare, {public}."),
            Problem.NEW: tr(
                "O que este computador usa responde rápido os famosos, mas leva {mine} para achar "
                "os outros; o da Cloudflare, {public}."
            ),
            Problem.LOST: tr(
                "O que este computador usa responde rápido os famosos, mas não respondeu {mine} "
                "das perguntas sobre os outros; o da Cloudflare, {public}."
            ),
        }[problem]
        (_, mine), (_, public) = self.sides
        parts = [
            tr("O DNS traduz o nome dos sites em endereços."),
            text.format(mine=mine, public=public),
        ]
        lost = _gap(self.lost_pct, self.public_lost_pct)
        if problem in (Problem.KNOWN, Problem.NEW) and lost is not None and lost >= LOST_PCT:
            parts.append(
                tr("E deixou {pct} das perguntas sem resposta em 2 segundos.").format(
                    pct=textfmt.pct(self.lost_pct, 0)
                )
            )
        return " ".join(parts)


def _gap(mine: float | None, other: float | None) -> float | None:
    return None if mine is None or other is None else mine - other


def _middle(values: Sequence[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return statistics.median(present) if present else None


def _mean(values: Sequence[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return statistics.fmean(present) if present else None


def dns_advice(runs: Sequence[RunMetrics]) -> DnsAdvice | None:
    """What these runs say together; ``None`` when the DNS in use is fine, or was not compared.
    The gaps are taken run by run: both servers saw the same moment of the connection."""
    compared = [m for m in runs if m.dns_public_new_loss_pct is not None]
    if not compared:
        return None
    known = _middle([_gap(m.dns_system_ms, m.dns_public_ms) for m in compared])
    new = _middle([_gap(m.dns_system_new_ms, m.dns_public_new_ms) for m in compared])
    lost = _mean([_gap(m.dns_system_new_loss_pct, m.dns_public_new_loss_pct) for m in compared])
    if not worth_changing(known, new, lost):
        return None
    return DnsAdvice(
        runs=len(compared),
        known_ms=_middle([m.dns_system_ms for m in compared]),
        public_known_ms=_middle([m.dns_public_ms for m in compared]),
        new_ms=_middle([m.dns_system_new_ms for m in compared]),
        public_new_ms=_middle([m.dns_public_new_ms for m in compared]),
        lost_pct=_mean([m.dns_system_new_loss_pct for m in compared]),
        public_lost_pct=_mean([m.dns_public_new_loss_pct for m in compared]),
    )


__all__ = ["KNOWN_MS", "LOST_PCT", "NEW_MS", "DnsAdvice", "Problem", "dns_advice", "worth_changing"]
