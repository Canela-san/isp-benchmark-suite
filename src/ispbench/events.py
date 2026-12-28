"""What happened in the home, as the person tells it: a new router, another plan, a visit of the
technician. It marks the charts and splits the runs in two, before and after."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ispbench import textfmt
from ispbench.domain import Milestone, Scenario, new_id
from ispbench.domain.clock import format_utc, parse_utc, utc_now
from ispbench.environment import Change
from ispbench.i18n import N_, tr
from ispbench.measured import Measured
from ispbench.storage import Database

MOST_TITLE = 80
USUAL = (
    N_("Troquei o roteador"),
    N_("Mudei de plano"),
    N_("Mudei o canal do Wi-Fi"),
    N_("O técnico veio"),
)
"""One click away, and what people most often want to compare before and after."""


def write(
    db: Database,
    title: str,
    at: datetime,
    *,
    scenario_id: str | None = None,
    notes: str = "",
    old: Milestone | None = None,
) -> Milestone:
    """Note one, or correct ``old``. Raises ``ValueError`` without a title, or in the future."""
    title = " ".join(title.split())[:MOST_TITLE]
    if not title:
        raise ValueError(tr("Diga o que aconteceu."))
    if at > datetime.now(UTC) + timedelta(minutes=1):
        raise ValueError(tr("Essa data ainda não chegou."))
    now = utc_now()
    made = Milestone(
        id=old.id if old else new_id(),
        scenario_id=scenario_id,
        at=format_utc(at),
        title=title,
        notes=notes.strip(),
        created_at=old.created_at if old else now,
        updated_at=now,
    )
    db.milestones.save(made)
    return made


def moment(event: Milestone) -> datetime:
    return parse_utc(event.at).astimezone()


def when_text(event: Milestone) -> str:
    return textfmt.when(moment(event), year=True)


def marks(events: Sequence[Milestone]) -> list[tuple[float, str]]:
    """For a chart over time, oldest first."""
    return sorted((parse_utc(e.at).timestamp(), e.title) for e in events)


def from_changes(found: Sequence[Change]) -> str:
    """A title for what the app itself noticed: ``Roteador: de TP-Link AX55 para AX90``."""
    telling = [c for c in found if c.another_scene] or list(found)
    return telling[0].sentence[:MOST_TITLE] if telling else ""


@dataclass(frozen=True, slots=True)
class Split:
    """The runs of one scenario on each side of an event."""

    event: Milestone
    scenario: Scenario
    before: tuple[Measured, ...]
    after: tuple[Measured, ...]

    @property
    def key(self) -> str:
        return f"{self.event.id}|{self.scenario.id}"


def split(event: Milestone, scenario: Scenario, items: Sequence[Measured]) -> Split:
    before = tuple(m for m in items if m.run.started_at < event.at)
    return Split(event, scenario, before, tuple(m for m in items if m.run.started_at >= event.at))


__all__ = [
    "USUAL",
    "Split",
    "from_changes",
    "marks",
    "moment",
    "split",
    "when_text",
    "write",
]
