"""Measurements that say less about the internet than about something else that was going on
(docs/plano/13-conforto-e-beleza.md, 13.4). Nothing leaves the numbers by itself: the person sees
the reason of each group and decides."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ispbench.domain import Run, RunStatus
from ispbench.domain.flags import (
    BACKGROUND_TRAFFIC,
    BAND_MISMATCH,
    CONTEXT_CHANGED,
    CPU_BUSY,
    MEDIUM_MISMATCH,
    VPN,
)
from ispbench.i18n import N_

CANCELLED = "cancelled"
REASONS = (
    (CANCELLED, N_("Interrompidas no meio"), N_("Têm só uma parte dos números.")),
    (VPN, N_("Com uma VPN ligada"), N_("Os dados deram uma volta por outra empresa. Elas já ficam "
                                       "de fora da nota da operadora.")),
    (CPU_BUSY, N_("Com o computador no limite"),
     N_("A internet pode ser mais rápida do que o número mostra.")),
    (BACKGROUND_TRAFFIC, N_("Com outros programas usando a internet"),
     N_("O teste dividiu a internet com um download ou uma chamada.")),
    (CONTEXT_CHANGED, N_("A conexão mudou no meio"),
     N_("Começou numa rede ou banda e terminou em outra.")),
    (MEDIUM_MISMATCH, N_("Pelo meio errado"),
     N_("O cenário é de cabo e ela foi por Wi-Fi, ou o contrário.")),
    (BAND_MISMATCH, N_("Na banda errada"),
     N_("O cenário é de uma banda do Wi-Fi e ela foi por outra.")),
)  # fmt: skip
"""From the surest to the least: a run is only in the first group it fits."""


@dataclass(frozen=True, slots=True)
class Suspect:
    reason: str
    title: str
    text: str
    run_ids: tuple[str, ...]


def suspects(runs: Iterable[Run], since: str = "") -> list[Suspect]:
    """Of the ones that still count and are not favorites, started after ``since``."""
    groups: dict[str, list[str]] = {}
    for run in runs:
        if run.ignored or run.starred or run.started_at <= since:
            continue
        marks = set(run.flags)
        if run.status is RunStatus.CANCELLED:
            marks.add(CANCELLED)
        reason = next((key for key, *_ in REASONS if key in marks), None)
        if reason is not None:
            groups.setdefault(reason, []).append(run.id)
    return [Suspect(key, title, text, tuple(groups[key]))
            for key, title, text in REASONS if key in groups]  # fmt: skip


__all__ = ["REASONS", "Suspect", "suspects"]
