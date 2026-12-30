"""The outage watch as the screens and the command line see it: on or off, what it is seeing, and
what it already saw."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from ispbench import textfmt
from ispbench.analysis import outages as analysis
from ispbench.analysis.cable import Cable
from ispbench.analysis.cable import cable as find_cable
from ispbench.analysis.outages import Availability, Day
from ispbench.config import Config
from ispbench.domain import Medium, Outage, Place, Scenario, WatchSpan
from ispbench.domain.clock import format_utc
from ispbench.i18n import N_, tr, trn
from ispbench.measured import measured
from ispbench.storage import Database
from ispbench.watch import state as state_module
from ispbench.watch.state import State, Status

PLACE_NAME = {
    Place.ISP: N_("Operadora"),
    Place.HOME: N_("Wi-Fi ou roteador"),
    Place.UNKNOWN: N_("Não deu para saber"),
}


def watched_scenario(db: Database, config: Config) -> Scenario | None:
    """The one chosen when the watch was turned on, else the active one, else the first."""
    known = {s.id: s for s in db.scenarios.list()}
    for wanted in (config.watch_scenario, config.active_scenario):
        if wanted in known:
            return known[wanted]
    return next(iter(known.values()), None)


@dataclass(frozen=True, slots=True)
class Seen:
    """What the watch knows of a scenario."""

    spans: list[WatchSpan]
    outages: list[Outage]
    now: datetime

    def by(self, medium: Medium | None) -> Seen:
        if medium is None:
            return self
        return Seen(
            [s for s in self.spans if s.medium is medium],
            [o for o in self.outages if o.medium is medium],
            self.now,
        )

    @property
    def media(self) -> dict[Medium | None, int]:
        """How many outages by each connection that was watched, and in all."""
        watched = {s.medium for s in self.spans}
        return {
            None: len(self.outages),
            **{
                m: sum(o.medium is m for o in self.outages)
                for m in (Medium.ETHERNET, Medium.WIFI)
                if m in watched
            },
        }

    def availability(self, days: int | None = None) -> Availability | None:
        since = None if days is None else self.now - timedelta(days=days)
        return analysis.availability(self.spans, self.outages, since=since, now=self.now)

    def days(self, count: int) -> list[Day]:
        """The last ``count`` days, without those before the watch existed."""
        today = self.now.astimezone().date()
        first = today - timedelta(days=count - 1)
        if self.spans:
            start = datetime.fromisoformat(self.spans[0].started_at).astimezone().date()
            first = max(first, start)
        return analysis.days(self.spans, self.outages, first=first, now=self.now)


def seen(
    db: Database,
    scenario_id: str,
    *,
    days: int | None = None,
    state: State | None = None,
    now: datetime | None = None,
) -> Seen:
    """``state``: what the watch is seeing now, which goes further than what it wrote down."""
    moment = now or datetime.now(UTC)
    since = "" if days is None else format_utc(moment - timedelta(days=days))
    spans = db.outages.spans(scenario_id)
    if state is not None and state.span_id is not None:
        until = format_utc(datetime.fromtimestamp(state.seen_at, UTC))
        spans = [analysis.reaching(s, until) if s.id == state.span_id else s for s in spans]
    return Seen(
        [s for s in spans if s.ended_at >= since], db.outages.list(scenario_id, since), moment
    )


def cable(db: Database, scenario_id: str, *, days: int | None = None) -> Cable | None:
    """The port of the cable of a scenario, from the runs and from what the watch saw."""
    since = "" if days is None else format_utc(datetime.now(UTC) - timedelta(days=days))
    runs = [m.run for m in measured(db, scenario_id=scenario_id, days=days)]
    return find_cable(runs, db.ports.list(scenario_id, since), db.outages.spans(scenario_id, since))


def current(now: Callable[[], float] = time.time) -> State | None:
    """What the watch sees now; ``None`` when nobody is watching."""
    found = state_module.read()
    return found if found is not None and found.alive(now()) else None


# --- in words -------------------------------------------------------------------------------------


def state_text(state: State) -> tuple[str, str]:
    """A title and a sentence."""
    if state.status is Status.DOWN and state.down_since is not None:
        from ispbench.watch.watcher import PLACE_TEXT

        since = datetime.fromtimestamp(state.down_since, UTC).astimezone()
        place = Place(state.place) if state.place else Place.UNKNOWN
        return (
            tr("Sem internet desde {time}").format(time=textfmt.clock(since)),
            tr(PLACE_TEXT[place]),
        )
    if state.status is Status.ELSEWHERE:
        return (
            tr("Esperando a rede de casa"),
            tr("O computador está sem rede ou em outra. O vigia volta sozinho."),
        )
    lasted = "" if state.since is None else textfmt.span(state.seen_at - state.since)
    title = tr("Vigiando há {time}").format(time=lasted) if lasted else tr("Vigiando")
    return title, tr("A internet está funcionando.")


def percent_text(value: float | None) -> str:
    """``99,98%``: two decimals, because 0,1% of a month is 43 minutes. Never rounded up to a
    100% that was not."""
    if value is None:
        return textfmt.DASH
    if value < 100:
        value = min(value, 99.99)
    return f"{textfmt.number(value, 2 if value < 100 else 0)}%"


def split_text(found: Availability) -> str:
    """``2 da operadora, 1 do Wi-Fi ou do roteador``."""
    isp, home = len(found.of(Place.ISP)), len(found.of(Place.HOME))
    parts = []
    if isp:
        parts.append(tr("{n} da operadora").format(n=isp))
    if home:
        parts.append(tr("{n} do Wi-Fi ou do roteador").format(n=home))
    if unknown := len(found.of(Place.UNKNOWN)):
        parts.append(tr("{n} sem saber de onde").format(n=unknown))
    return ", ".join(parts)


def falls_text(count: int) -> str:
    return trn("{n} queda", "{n} quedas", count).format(n=count)


def first_day(found: list[Day]) -> date | None:
    return found[-1].day if found else None
