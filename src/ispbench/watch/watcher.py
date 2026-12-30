"""The outage watch at work: one probe a second, what it saw in the database, and a word to the
person (docs/adr/0019).

It is made to be forgotten: no window, no route through the app, next to no processor. It only
looks at the connection of one scenario: on the network of a café there is nothing to write down.
"""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
import sys
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

from ispbench import config as config_module
from ispbench import paths, textfmt
from ispbench.campaigns.notify import notify
from ispbench.config import Config
from ispbench.domain import Medium, Outage, Place, PortDrop, Scenario, WatchSpan, new_id
from ispbench.domain.clock import format_utc, parse_utc
from ispbench.egress import Link
from ispbench.i18n import N_, tr, trn, using
from ispbench.netinfo import NetContext
from ispbench.storage import Database, SchemaTooNewError
from ispbench.watch import state as state_module
from ispbench.watch.detector import CameBack, Detector, Event, Look, NeverMind, Slept, WentDown
from ispbench.watch.ports import Blinked, Dropped, PortEvent, PortWatch, Recovered
from ispbench.watch.state import State, Status

SERVERS = ("1.1.1.1", "8.8.8.8", "9.9.9.9")
"""Cloudflare, Google and Quad9, one at a time: each is asked once every three seconds."""
EVERY_S = 1.0
ANSWER_S = 0.9
"""Later than this it is as good as no answer: the next look is due."""
LOOK_AROUND_S = 120.0
"""How often to check which network this is. It starts a few programs, so not every second."""
ELSEWHERE_S = 20.0
BEAT_S = 30.0
KEEP_S = 15 * 60.0
"""How often a stretch of watching is written down while nothing happens."""
LEFT_S = 30 * 60.0
"""Off the network for this long, the computer was taken away: that is not an outage."""
TELL_AFTER_S = 20.0
PORTS_S = 2.0
"""How often to read the speed of the cable's port: a small file of the system."""
NIGHT = (23, 7)
SUMMARY_HOUR = 8

PLACE_TEXT = {
    Place.ISP: N_("O roteador responde: a queda é da operadora ou da linha."),
    Place.HOME: N_("O roteador não responde: confira o Wi-Fi, o cabo e o próprio roteador."),
    Place.UNKNOWN: N_("Não deu para saber se é do roteador ou da operadora."),
}


class ProgramReplacedError(RuntimeError):
    """The app was updated under our feet: the system should start the new one."""


@dataclass(slots=True)
class World:
    """What the watch touches outside of itself, so the tests can hand it another."""

    echo: Callable[[str], Awaitable[bool]]
    context: Callable[[], NetContext]
    links: Callable[[], list[Link]]
    wall: Callable[[], float] = time.time
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    tell: Callable[[str, str], object] = notify
    ports: Callable[[], Mapping[str, float]] = dict


def system_world() -> World:
    from ispbench import netinfo
    from ispbench.probes import IcmpUnavailableError, net, system_icmp

    try:
        icmp = system_icmp()
    except IcmpUnavailableError:

        async def echo(address: str) -> bool:
            port = 443 if address in SERVERS else 80
            return (await net.tcp_connect(address, port, timeout=ANSWER_S)).answered

    else:

        async def echo(address: str) -> bool:
            return (await icmp.echo(address, timeout=ANSWER_S)).answered

    return World(echo=echo, context=netinfo.collect, links=netinfo.links, ports=netinfo.ports)


@dataclass(frozen=True, slots=True)
class Here:
    scenario_id: str
    medium: Medium | None


def scenario_here(db: Database, context: NetContext, preferred: str | None) -> Scenario | None:
    """Whose connection this is. By the name of the Wi-Fi when it was measured before; else, and by
    the cable, the chosen scenario."""
    if not context.connected or context.iface_kind is Medium.CELLULAR:
        return None
    scenarios = db.scenarios.list()
    scenarios.sort(key=lambda s: s.id != preferred)
    if not scenarios:
        return None
    ssid = context.wifi.ssid if context.wifi is not None else None
    if ssid is not None:
        for scenario in scenarios:
            if ssid in db.runs.networks(scenario.id):
                return scenario
        if db.runs.networks(scenarios[0].id):
            return None
    first = scenarios[0]
    if first.only_one_medium and context.iface_kind not in (None, first.medium):
        return None
    return first


def _stamp(seconds: float) -> str:
    return format_utc(datetime.fromtimestamp(seconds, UTC))


def _local(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC).astimezone()


class Watcher:
    def __init__(
        self,
        world: World,
        *,
        db_path: Path | None = None,
        state_path: Path | None = None,
        settings: Callable[[], Config] = config_module.load,
    ) -> None:
        self.world = world
        self.db_path = db_path or paths.database_path()
        self.state_path = state_path
        self.settings = settings
        self.detector = Detector()
        self.here: Here | None = None
        self.span: WatchSpan | None = None
        self.outage: Outage | None = None
        self.ports = PortWatch()
        self.drops: dict[str, PortDrop] = {}
        """Of each port, the drop going on now."""
        self._ports_at = 0.0
        self._gateway: str | None = None
        self._turn = 0
        self._look_around_at = 0.0
        self._beat_at = 0.0
        self._keep_at = 0.0
        self._last_seen = 0.0
        self._weighed = False
        """Whether to tell the outage going on was already decided, and what was."""
        self._told = False
        self._summary_on: str | None = None
        self._telling: set[asyncio.Task[object]] = set()
        self._program = _program_mark()

    # --- the loop -------------------------------------------------------------------------------

    async def run(self, stop: asyncio.Event) -> None:
        self._pick_up()
        try:
            while not stop.is_set():
                began = self.world.wall()
                if began >= self._look_around_at:
                    await self._look_around(began)
                if self.here is None:
                    self._beat(began, Status.ELSEWHERE)
                    await self._rest(ELSEWHERE_S, stop)
                    self._look_around_at = 0.0
                    continue
                await self._second(began)
                spent = self.world.wall() - began
                await self._rest(max(0.0, EVERY_S - max(0.0, spent)), stop)
        finally:
            self._finish_span(self._last_seen)
            self._finish_drops(self._last_seen)
            if self._telling:
                await asyncio.wait(self._telling, timeout=5)

    async def _rest(self, seconds: float, stop: asyncio.Event) -> None:
        sleeping = asyncio.ensure_future(self.world.sleep(seconds))
        stopping = asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait((sleeping, stopping), return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeping.cancel()
            stopping.cancel()

    async def _second(self, now: float) -> None:
        look = await self._look(now)
        if look.internet and self.detector.was_offline:
            # Back on a network: maybe on another one.
            await self._look_around(now)
            if self.here is None:
                return
        for event in self.detector.feed(look):
            self._note(event)
        self._last_seen = now
        if now >= self._ports_at:
            self._ports_at = now + PORTS_S
            for change in self.ports.feed(now, self.world.ports()):
                self._note_port(change, now)
        down = self.detector.down_since
        if down is not None:
            if self.detector.was_offline and now - down > LEFT_S:
                self._leave(down)
                return
            if not self._weighed and now - down >= TELL_AFTER_S:
                self._announce(down, now)
        self._beat(now, Status.OK if down is None else Status.DOWN)

    async def _look(self, now: float) -> Look:
        servers = SERVERS if self.detector.in_doubt else (SERVERS[self._turn % len(SERVERS)],)
        self._turn += 1
        asked = [self.world.echo(address) for address in servers]
        if self._gateway is not None:
            asked.append(self.world.echo(self._gateway))
        answers = await asyncio.gather(*asked)
        internet = any(answers[: len(servers)])
        gateway = answers[-1] if self._gateway is not None else None
        # Asking the system is only worth it when nobody answers.
        connected = internet or gateway is True or bool(self.world.links())
        return Look(now, internet, gateway, connected)

    # --- where we are ---------------------------------------------------------------------------

    async def _look_around(self, now: float) -> None:
        self._look_around_at = now + LOOK_AROUND_S
        context = await asyncio.to_thread(self.world.context)
        if not context.connected:
            return  # an outage may be starting: here is still here
        with Database.open(self.db_path) as db:
            scenario = scenario_here(db, context, self.settings().watch_scenario)
        here = None if scenario is None else Here(scenario.id, context.iface_kind)
        self._gateway = context.gateway_v4
        if here == self.here:
            return
        if self.here is not None:
            down = self.detector.down_since
            if down is not None and (here is None or here.scenario_id != self.here.scenario_id):
                self._leave(down)  # it was not an outage: the computer changed place
            elif down is not None:  # the cable went, and the Wi-Fi took over
                self._note(CameBack(now, down, self.detector.place))
            self._finish_span(self._last_seen)
            self._finish_drops(self._last_seen)
        self.here = here
        if here is not None:
            self.detector = Detector()
            with Database.open(self.db_path) as db:
                self.ports = PortWatch(db.runs.best_port(here.scenario_id))
            self._start_span(now)

    def _leave(self, since: float) -> None:
        """The computer was taken out of the network: there was no outage from ``since`` on."""
        self._note(NeverMind(since))
        self._finish_span(since)
        self._finish_drops(since)
        self.detector.forget()
        self.here = None

    # --- what is kept ---------------------------------------------------------------------------

    def _write(self, work: Callable[[Database], None]) -> None:
        try:
            with Database.open(self.db_path) as db:
                work(db)
        except sqlite3.IntegrityError:
            # The scenario was deleted, or the person went back to an older copy.
            self.span = self.outage = None
            self.drops.clear()
            self.here = None
            self._look_around_at = 0.0
            self.detector.forget()
        except sqlite3.OperationalError:
            pass  # busy for too long: the next write says the same and more

    def _pick_up(self) -> None:
        """What a watch that was killed left without an end."""
        last = state_module.read(self.state_path)
        self._summary_on = last.summary_on if last is not None else None

        def work(db: Database) -> None:
            seen = _stamp(last.seen_at) if last is not None else ""
            for outage in db.outages.still_down():
                db.outages.save(replace(outage, ended_at=max(seen, outage.started_at)))
            for drop in db.ports.still_down():
                db.ports.save(replace(drop, ended_at=max(seen, drop.started_at)))
            if last is None or last.span_id is None or last.scenario_id is None:
                return
            for span in db.outages.spans(last.scenario_id):
                if span.id == last.span_id and span.ended_at < seen:
                    db.outages.save_span(replace(span, ended_at=seen))

        self._write(work)

    def _start_span(self, now: float) -> None:
        assert self.here is not None  # noqa: S101 - the caller found where we are
        span = WatchSpan(
            id=new_id(), scenario_id=self.here.scenario_id, started_at=_stamp(now),
            ended_at=_stamp(now), medium=self.here.medium,
        )  # fmt: skip
        self.span, self._keep_at, self._beat_at = span, now + KEEP_S, 0.0
        self._last_seen = now
        self._write(lambda db: db.outages.save_span(span))

    def _finish_span(self, at: float) -> None:
        if self.span is not None:
            span = replace(self.span, ended_at=max(self.span.started_at, _stamp(at)))
            self._write(lambda db: db.outages.save_span(span))
        self.span = None

    def _note(self, event: Event) -> None:
        if self.here is None:
            return
        match event:
            case WentDown(at, place):
                outage = Outage(
                    id=new_id(), scenario_id=self.here.scenario_id, started_at=_stamp(at),
                    place=place, medium=self.here.medium,
                )  # fmt: skip
                self.outage, self._beat_at = outage, 0.0
                self._told = self._weighed = False
                self._write(lambda db: db.outages.save(outage))
            case CameBack(at, since, place):
                if self.outage is not None:
                    ended = replace(self.outage, ended_at=_stamp(at), place=place)
                    self._write(lambda db: db.outages.save(ended))
                self.outage, self._beat_at = None, 0.0
                if self._told:
                    self._announce_back(since, at)
            case NeverMind():
                if self.outage is not None:
                    gone = self.outage.id
                    self._write(lambda db: db.outages.delete([gone]))
                self.outage, self._told = None, False
            case Slept(since, at):
                self.ports.forget()
                self._finish_span(since)
                if self.here is not None:
                    self._start_span(at)
                self._look_around_at = 0.0

    def _finish_drops(self, at: float) -> None:
        """Nobody is looking at the port any more: the drops end where they were last seen."""
        for drop in self.drops.values():
            ended = replace(drop, ended_at=max(drop.started_at, _stamp(at)))
            self._write(partial(_save_drop, ended))
        self.drops.clear()

    def _note_port(self, event: PortEvent, now: float) -> None:
        if self.here is None:
            return
        drop: PortDrop | None = None
        match event:
            case Dropped(port, at, before, after):
                drop = PortDrop(
                    id=new_id(), scenario_id=self.here.scenario_id, started_at=_stamp(at),
                    before_mbps=before, after_mbps=after,
                )  # fmt: skip
                self.drops[port] = drop
                self._announce_port(before, after, now)
            case Blinked(_, at, until, before):
                drop = PortDrop(
                    id=new_id(), scenario_id=self.here.scenario_id, started_at=_stamp(at),
                    ended_at=_stamp(until), before_mbps=before, after_mbps=0,
                )  # fmt: skip
            case Recovered(port, at):
                going = self.drops.pop(port, None)
                if going is not None:
                    drop = replace(going, ended_at=max(going.started_at, _stamp(at)))
        if drop is not None:
            kept = drop
            self._write(lambda db: db.ports.save(kept))

    def _announce_port(self, before: float, after: float, now: float) -> None:
        config = self.settings()
        if config.watch_notify == "none" or _at_night(now):
            return
        with using(config.language):
            self._tell(
                tr("O cabo caiu para {speed}").format(speed=textfmt.link(after)),
                tr(
                    "A porta de rede estava a {before}. Costuma ser um cabo, um conector ou uma "
                    "porta com defeito."
                ).format(before=textfmt.link(before)),
            )

    def _beat(self, now: float, status: Status) -> None:
        if now < self._beat_at:
            return
        self._beat_at = now + BEAT_S
        if _program_mark() != self._program:
            raise ProgramReplacedError
        self._sum_up(now)
        # Not in the middle of an outage: it may turn out that the computer was taken away.
        if self.span is not None and now >= self._keep_at and status is Status.OK:
            self._keep_at = now + KEEP_S
            span = replace(self.span, ended_at=_stamp(now))
            self._write(lambda db: db.outages.save_span(span))
        since = parse_utc(self.span.started_at).timestamp() if self.span is not None else None
        with contextlib.suppress(OSError):
            state_module.write(
                State(
                    status=status,
                    seen_at=now,
                    since=since,
                    scenario_id=self.here.scenario_id if self.here is not None else None,
                    span_id=self.span.id if self.span is not None else None,
                    down_since=self.detector.down_since,
                    place=str(self.detector.place) if status is Status.DOWN else None,
                    summary_on=self._summary_on,
                ),
                self.state_path,
            )

    # --- telling --------------------------------------------------------------------------------

    def _tell(self, title: str, text: str) -> None:
        """Out of the way: showing a notice may take a second, and the watch goes on."""
        task: asyncio.Task[object] = asyncio.create_task(
            asyncio.to_thread(self.world.tell, title, text)
        )
        self._telling.add(task)
        task.add_done_callback(self._telling.discard)

    def _announce(self, since: float, now: float) -> None:
        self._weighed = True
        config = self.settings()
        if config.watch_notify != "each" or _at_night(now):
            return
        self._told = True
        with using(config.language):
            self._tell(
                tr("A internet caiu às {time}").format(time=textfmt.clock(_local(since))),
                tr(PLACE_TEXT[self.detector.place]),
            )

    def _announce_back(self, since: float, now: float) -> None:
        self._told = False
        with using(self.settings().language):
            self._tell(
                tr("A internet voltou"),
                tr("Ficou {time} fora, das {start} às {end}.").format(
                    time=textfmt.seconds(now - since),
                    start=textfmt.clock(_local(since)),
                    end=textfmt.clock(_local(now)),
                ),
            )

    def _sum_up(self, now: float) -> None:
        """Once a day, in the morning, for who prefers one notice to several."""
        local = _local(now)
        today = local.date().isoformat()
        if self._summary_on is None:
            self._summary_on = today
        if local.hour < SUMMARY_HOUR or self._summary_on == today:
            return
        self._summary_on = today
        config = self.settings()
        if config.watch_notify != "daily" or self.here is None:
            return
        start = local.replace(hour=SUMMARY_HOUR, minute=0, second=0, microsecond=0)
        with Database.open(self.db_path) as db:
            found = db.outages.list(self.here.scenario_id, format_utc(start - timedelta(days=1)))
        if not found:
            return
        lost = sum(outage_seconds(o, now) for o in found)
        with using(config.language):
            self._tell(
                trn("{n} queda desde ontem", "{n} quedas desde ontem", len(found)).format(
                    n=len(found)
                ),
                tr("A internet ficou {time} fora, ao todo.").format(time=textfmt.seconds(lost)),
            )


def _save_drop(drop: PortDrop, db: Database) -> None:
    db.ports.save(drop)


def outage_seconds(outage: Outage, now: float) -> float:
    end = now if outage.ended_at is None else parse_utc(outage.ended_at).timestamp()
    return max(0.0, end - parse_utc(outage.started_at).timestamp())


def _at_night(now: float) -> bool:
    start, end = NIGHT
    return (hour := _local(now).hour) >= start or hour < end


def _program_mark() -> tuple[int, int] | None:
    """Changes when the installed app is replaced. Only the packaged one: the source tree is
    edited all the time."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        found = Path(sys.executable).stat()
    except OSError:
        return 0, 0
    return found.st_ino, found.st_mtime_ns


__all__ = ["ProgramReplacedError", "SchemaTooNewError", "Watcher", "World", "scenario_here",
           "system_world"]  # fmt: skip
