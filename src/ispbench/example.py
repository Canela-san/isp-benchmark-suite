"""A made-up home to try the charts with, before having data of one's own (docs/plano/13, 13.7).

Six weeks: three with "Operadora A", a new contract, three with "Operadora B". B is faster and gets
slow in the evening, more so when it rains; A answers sooner and holds. The home is drawn, and each
run by Wi-Fi was made at a place of it, so that the map has something to show. It goes in a
database of its own, so it never mixes with what the person measured. The same day always gives the
same numbers.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ispbench import METHOD_VERSION, __version__
from ispbench.analysis.microcuts import RATE
from ispbench.domain import (
    AccessTech,
    Computer,
    Direction,
    EventKind,
    FloorPlan,
    LatencySeries,
    Medium,
    Milestone,
    Outage,
    Phase,
    Place,
    PortDrop,
    ProbeKind,
    Profile,
    ResultStatus,
    Run,
    RunBundle,
    RunEvent,
    RunStatus,
    Scenario,
    ThroughputKind,
    ThroughputTest,
    Trigger,
    WatchSpan,
    WifiStandard,
    new_id,
)
from ispbench.domain import flags as run_flags
from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.clock import format_utc
from ispbench.domain.floorplan import Floor
from ispbench.i18n import tr
from ispbench.storage import Database
from ispbench.targets import DNS_PUBLIC, DNS_SYSTEM, DNS_SYSTEM_NEW, GATEWAY, ISP_EDGE

PER_DAY = 12
DAYS = 42
SWITCHED = 21
"""Days ago the other ISP came in."""
CABLE_AT = (6.6, 5.9)
"""Between these days ago the plug of the cable was loose, and the port went down to 100 Mbps."""
ROUTER_AT = 10
"""Days ago the router was replaced."""
ZONE = "America/Sao_Paulo"
COMPUTER = Computer(
    id="e" * 32, name="Notebook", maker="Exemplo", model="X14", form="laptop",
    cpu="i5-8250U", cores=4, memory_gb=16, system="Ubuntu 26.04",
    created_at="2026-01-01T00:00:00.000Z", updated_at="2026-01-01T00:00:00.000Z",
)  # fmt: skip


PLAN = "e" * 32
_Spots = tuple[tuple[float, float, float], ...]


def _rooms() -> tuple[tuple[str, float, float, _Spots], ...]:
    """The room, its signal, how much of the speed gets there, and the places where the computer
    is: ``(x, y, how much better or worse than the middle of the room)``."""
    return (
        (tr("Sala"), -44.0, 0.95, ((2.0, 2.0, 2.0), (3.6, 1.0, -1.0), (1.1, 3.2, -1.0))),
        (tr("Escritório"), -56.0, 0.80, ((5.0, 1.3, 2.0), (6.6, 3.0, -2.0))),
        (tr("Quarto"), -67.0, 0.50, ((8.1, 1.2, 2.0), (9.8, 2.7, -2.0))),
        (tr("Cozinha"), -74.0, 0.27, ((7.2, 6.2, 2.0), (9.7, 6.9, -2.0))),
    )


def draw_home(at: str) -> FloorPlan:
    """The home of the example, with the router in the living room."""
    floor = Floor(id="f1")
    rooms = (
        (tr("Sala"), (0, 0), (4200, 4000)), (tr("Escritório"), (4200, 0), (7400, 4000)),
        (tr("Quarto"), (7400, 0), (10_600, 4000)), (tr("Corredor"), (0, 4000), (10_600, 5000)),
        (tr("Banheiro"), (0, 5000), (2600, 7600)), (tr("Lavanderia"), (2600, 5000), (6400, 7600)),
        (tr("Cozinha"), (6400, 5000), (10_600, 7600)),
    )  # fmt: skip
    for _, a, b in rooms:
        floor = edit.with_walls(floor, edit.rectangle(a, b))
    for name, a, b in rooms:
        floor = edit.with_room(floor, ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2), name)
    for kind, x, y in (
        ("door", 0, 2300), ("door", 3300, 4000), ("door", 5000, 4000), ("door", 8200, 4000),
        ("door", 1800, 5000), ("door", 5900, 5000), ("door", 7200, 5000),
        ("window", 2100, 0), ("window", 5800, 0), ("window", 9000, 0), ("window", 10_600, 6300),
    ):  # fmt: skip
        wall = min(floor.walls, key=lambda w: shapes.off_line((x, y), *floor.ends(w)))
        floor = edit.with_opening(floor, wall.id, kind, math.dist(floor.ends(wall)[0], (x, y)))
    for (_, a, b), finish in zip(rooms, (
        "wood", "wood", "wood", "tile", "small_tile", "tile", "tile"), strict=True):  # fmt: skip
        floor = edit.with_finish(floor, ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2), finish, "")
    for kind, place, angle in (
        ("rug", (2250, 1900), 0), ("tv", (2350, 330), 0), ("sofa", (2250, 3000), 180),
        ("coffee_table", (2250, 1950), 0), ("plant", (3800, 420), 0), ("lamp", (3750, 3000), 0),
        ("desk", (5800, 420), 0), ("office_chair", (5800, 1080), 180),
        ("bookcase", (7130, 2200), 90), ("armchair", (4900, 3150), 130),
        ("bed", (9000, 1150), 0), ("nightstand", (7950, 340), 0), ("nightstand", (10_050, 340), 0),
        ("wardrobe", (10_200, 2900), 90), ("toilet", (500, 5450), 0),
        ("washbasin", (1000, 7270), 180),
        ("shower", (2030, 7030), 0), ("washer", (2980, 5420), 0), ("laundry_sink", (3680, 5400), 0),
        ("clothesline", (4000, 7150), 0), ("fridge", (10_120, 5450), 0), ("stove", (9350, 5420), 0),
        ("sink", (8380, 5400), 0), ("round_table", (8700, 6650), 0),
    ):  # fmt: skip
        floor = edit.with_thing(floor, kind, place, angle)
    floor = edit.with_device(floor, "router", (600, 500))
    return FloorPlan(id=PLAN, title=tr("Casa"), floors=(floor,), created_at=at, updated_at=at)


class _Isp:
    """How one of them behaves at each hour."""

    def __init__(
        self, rng: random.Random, *, down: float, up: float, ms: float, evening: float,
        rain: float, days_vary: float,
    ) -> None:  # fmt: skip
        self.rng = rng
        self.down, self.up, self.ms = down, up, ms
        self.evening, self.rain = evening, rain
        self.today = {d: rng.gauss(1.0, days_vary) for d in range(-1, DAYS + 2)}
        self.wet = {d for d in range(DAYS + 2) if rng.random() < 0.22}

    def at(self, moment: datetime, days_ago: int) -> tuple[float, float, float, bool]:
        """Download, upload, latency and whether it rains."""
        hour = moment.hour + moment.minute / 60
        busy = math.exp(-((hour - 21) ** 2) / 8)
        wet = days_ago in self.wet and 12 <= hour <= 22
        share = self.today[days_ago] * (1 - self.evening * busy) * (1 - self.rain * wet)
        gauss = self.rng.gauss
        down = self.down * max(0.05, share * gauss(1, 0.035))
        up = self.up * max(0.05, share * gauss(1, 0.03))
        ms = self.ms * (1 + 1.3 * self.evening * busy + self.rain * wet) + abs(gauss(0, 0.7))
        return down, up, ms, wet


def _series(
    rng: random.Random, target: str, ms: float, jitter: float, loss: float,
    *, phase: Phase = Phase.IDLE, probe: ProbeKind = ProbeKind.ICMP, sent: int = 60,
    version: int = 4,
) -> LatencySeries:  # fmt: skip
    lost = sum(rng.random() < loss / 100 for _ in range(sent))
    middle = max(0.3, ms * rng.gauss(1, 0.02))
    return LatencySeries(
        target_id=target, address=None, probe=probe, ip_version=version, phase=phase, sent=sent,
        received=sent - lost, loss_pct=round(100 * lost / sent, 3),
        rtt_min_ms=round(middle * 0.9, 3),
        rtt_p50_ms=round(middle, 3), rtt_p95_ms=round(middle + 3.2 * jitter, 3),
        rtt_p99_ms=round(middle + 5 * jitter, 3), rtt_max_ms=round(middle + 7 * jitter, 3),
        rtt_mean_ms=round(middle + 0.4 * jitter, 3), rtt_stdev_ms=round(jitter * 1.2, 3),
        jitter_ms=round(max(0.05, jitter * rng.gauss(1, 0.12)), 3), max_loss_burst=min(lost, 3),
    )  # fmt: skip


def _speed(
    rng: random.Random, direction: Direction, mbps: float, shaky: float, start_ms: int
) -> ThroughputTest:
    samples = []
    level = 1.0
    for step in range(40):
        level = 0.75 * level + 0.25 * rng.gauss(1, shaky)
        rising = 1 - math.exp(-(step + 1) / 3)
        samples.append((start_ms + 250 * step, round(max(0.5, mbps * rising * level), 2)))
    steady = sorted(v for _, v in samples[8:])
    return ThroughputTest(
        kind=ThroughputKind.INTERNET, provider="cloudflare", direction=direction,
        status=ResultStatus.OK, streams=6, duration_s=10.0,
        bytes=int(sum(v for _, v in samples) * 0.25 * 125_000),
        mbps_mean=round(sum(steady) / len(steady), 2), mbps_p50=round(steady[len(steady) // 2], 2),
        mbps_p90=round(steady[int(len(steady) * 0.9)], 2), samples=tuple(samples),
    )  # fmt: skip


def _run(
    rng: random.Random, scenario: Scenario, isp: _Isp, moment: datetime, days_ago: int,
    room: tuple[str, float, float] | None, new_router: bool, port: float = 1000.0,
    spot: tuple[float, float] | None = None,
) -> RunBundle:  # fmt: skip
    down, up, ms, wet = isp.at(moment, days_ago)
    jitter, loss, home_ms = 0.6 + 0.02 * ms, 0.02 + 0.5 * wet, 0.5
    cable = room is None
    if cable and port < 1000:
        down, up = min(down, 0.94 * port), min(up, 0.94 * port)
        jitter, loss = jitter + 2.5, loss + 0.9
    signal, name = None, None
    values: dict[str, Any] = {}
    if room is not None:
        name, signal, reach = room
        signal = signal + (5 if new_router else 0) + rng.gauss(0, 2)
        reach = min(0.97, reach * (1.25 if new_router else 1.0))
        agreed = (1201.0 if new_router else 866.0) * reach
        down, up = min(down, 0.68 * agreed * rng.gauss(1, 0.06)), min(up, 0.6 * agreed)
        home_ms = 2.0 + max(0.0, -50 - signal) * 0.16
        jitter += 0.6 + max(0.0, -55 - signal) * 0.18
        loss += max(0.0, -68 - signal) * 0.06
        values = {
            "wifi_standard": WifiStandard.WIFI6,
            "wifi_freq_mhz": 5180, "wifi_channel": 36, "wifi_width_mhz": 80,
            "wifi_rssi_dbm": round(signal), "wifi_rx_mbps": round(agreed, 1),
            "wifi_tx_mbps": round(agreed * 0.9, 1),
        }  # fmt: skip
    failed = wet and rng.random() < 0.06
    edge = home_ms + 0.35 * ms
    far = home_ms + ms
    bloat = (38 if isp.evening > 0.2 else 9) * rng.gauss(1, 0.15)
    latency = [
        *(_series(rng, t, far + extra, jitter, loss) for t, extra in
          (("cloudflare", 0.0), ("google", 1.2), ("quad9", 2.1))),
        *(_series(rng, t, far + 0.8, jitter, loss, version=6) for t in ("cloudflare", "google")),
        _series(rng, GATEWAY, home_ms, jitter * (0.2 if cable else 0.6), 0.0),
        _series(rng, ISP_EDGE, edge, jitter * 0.5, 0.0),
        _series(rng, "valve-gru", far + 2.5, jitter, loss),
        _series(rng, "aws-us", far + 118, jitter * 1.4, loss),
        _series(rng, DNS_SYSTEM, far * 0.7 + 2, 1.0, 0.0, probe=ProbeKind.DNS, sent=20),
        _series(rng, DNS_PUBLIC, far + 1, 1.0, 0.0, probe=ProbeKind.DNS, sent=20),
        _series(rng, DNS_SYSTEM_NEW, far + 45, 8.0, 0.0, probe=ProbeKind.DNS, sent=12),
        _series(rng, "web-google", 3.1 * far + 12, 3.0, 0.0, probe=ProbeKind.HTTPS, sent=6),
    ]  # fmt: skip
    speeds: tuple[ThroughputTest, ...] = ()
    flags: list[str] = []
    if failed:
        flags.append(run_flags.SPEED_TEST_FAILED)
    else:
        shaky = 0.05 + 0.10 * isp.evening * math.exp(-((moment.hour - 21) ** 2) / 8)
        shaky += 0.0 if cable else 0.04
        speeds = (
            _speed(rng, Direction.DOWNLOAD, down, shaky, 20_000),
            _speed(rng, Direction.UPLOAD, up, shaky, 32_000),
        )
        latency += [
            _series(rng, "cloudflare", far + bloat, 3 * jitter, loss, phase=Phase.DOWNLOAD),
            _series(rng, "cloudflare", far + 1.4 * bloat, 3 * jitter, loss, phase=Phase.UPLOAD),
        ]
    if rng.random() < 0.04:
        flags.append(run_flags.BACKGROUND_TRAFFIC)
    latency.append(_series(rng, "cloudflare", far, jitter, 0.0, phase=Phase.MICRO, sent=20 * RATE))
    cuts = tuple(
        RunEvent(
            t_ms=5000 + 1000 * k,
            kind=EventKind.MICRO_CUT,
            duration_ms=rng.randint(120, 400),
            detail={"target": "cloudflare", "home": not cable},
        )
        for k in range(int(rng.random() < loss) + int(not cable and rng.random() < 0.2))
    )
    run = Run(
        id=new_id(), scenario_id=scenario.id, profile=Profile.STANDARD, trigger=Trigger.SCHEDULED,
        status=RunStatus.PARTIAL if failed else RunStatus.OK, started_at=format_utc(moment),
        ended_at=format_utc(moment + timedelta(seconds=60)), local_tz=ZONE,
        app_version=__version__, method_version=METHOD_VERSION, os="Linux",
        iface_kind=Medium.ETHERNET if cable else Medium.WIFI,
        link_mbps=port if cable else None, isp_name_seen=scenario.isp_name,
        computer_id=COMPUTER.id, adapter_name="Realtek RTL8111" if cable else "Qualcomm QCA6174",
        router_name="TP-Link AX55" if new_router else tr("Roteador da operadora"), room=name,
        spot=spot, plan_id=PLAN if spot else None,
        tags=(tr("chuva"),) if wet else (), flags=tuple(flags),
        context={"netinfo": {"on_battery": False}}, **values,
    )  # fmt: skip
    return RunBundle(
        run=run, latency=tuple(latency), throughput=speeds, events=cuts, computer=COMPUTER
    )


def _outages(rng: random.Random, scenario: Scenario, first: datetime, days: int, count: int
             ) -> Iterator[Outage]:  # fmt: skip
    for _ in range(count):
        start = first + timedelta(days=rng.random() * days)
        at_home = rng.random() < 0.3
        lasted = timedelta(seconds=rng.choice((25, 40, 70, 180, 420, 1500)))
        yield Outage(
            id=new_id(), scenario_id=scenario.id, started_at=format_utc(start),
            ended_at=format_utc(start + lasted), place=Place.HOME if at_home else Place.ISP,
            medium=Medium.ETHERNET,
        )  # fmt: skip


def fill(db: Database, now: datetime | None = None, *, per_day: int = PER_DAY) -> None:
    """Put the example in an empty database."""
    today = (now or datetime.now(UTC)).astimezone()
    rng = random.Random(today.toordinal())  # noqa: S311 - made-up numbers
    start = today.replace(minute=0, second=0, microsecond=0)
    made = format_utc(start - timedelta(days=DAYS))

    def home(letter: str, tech: AccessTech, down: float, up: float, price: float) -> Scenario:
        return Scenario(
            id=new_id(), title=f"Operadora {letter} · {tr('Casa')}", isp_name=f"Operadora {letter}",
            access_tech=tech, plan_down_mbps=down, plan_up_mbps=up, medium=Medium.ANY,
            location_label=tr("Casa"), plan_id=PLAN, price_month=price, created_at=made,
            updated_at=made,
        )  # fmt: skip

    a = home("A", AccessTech.FIBER, 500.0, 250.0, 109.9)
    b = home("B", AccessTech.CABLE, 700.0, 350.0, 119.9)
    of_a = _Isp(rng, down=520, up=262, ms=7.5, evening=0.08, rain=0.0, days_vary=0.015)
    of_b = _Isp(rng, down=715, up=342, ms=13.5, evening=0.42, rain=0.18, days_vary=0.04)
    rooms = _rooms()
    bundles = []
    for step in range(DAYS * per_day):
        moment = start - timedelta(hours=24 / per_day * step, minutes=rng.randint(0, 9))
        days_ago = (today.date() - moment.date()).days
        scenario, isp = (b, of_b) if days_ago < SWITCHED else (a, of_a)
        new_router = days_ago < ROUTER_AT
        ago = (today - moment).total_seconds() / 86_400
        port = 100.0 if CABLE_AT[1] < ago < CABLE_AT[0] else 1000.0
        bundles.append(_run(rng, scenario, isp, moment, days_ago, None, new_router, port))
        # Not the same room at the same time.
        name, signal, reach, spots = rooms[(step + days_ago) % len(rooms)]
        x, y, better = spots[step // len(rooms) % len(spots)]
        there = name, signal + better, reach * (1 + 0.03 * better)
        later = moment + timedelta(minutes=2)
        bundles.append(_run(rng, scenario, isp, later, days_ago, there, new_router, spot=(x, y)))
    bundles.sort(key=lambda bundle: bundle.run.started_at)
    bundles[-3] = replace(bundles[-3], run=replace(bundles[-3].run, starred=True))
    db.plans.save(draw_home(made))
    db.scenarios.add(a)
    db.scenarios.add(b)
    db.runs.add_many(bundles)
    db.runs.mark_ports(b.id)
    for since, until, speed in ((*CABLE_AT, 100.0), (13.2, 13.1999, 0.0), (13.1, 13.0999, 0.0)):
        db.ports.save(
            PortDrop(
                id=new_id(),
                scenario_id=b.id,
                before_mbps=1000.0,
                after_mbps=speed,
                started_at=format_utc(today - timedelta(days=since)),
                ended_at=format_utc(today - timedelta(days=until)),
            )
        )
    for scenario, first, days, falls in (
        (a, DAYS, DAYS - SWITCHED, 3),
        (b, SWITCHED, SWITCHED, 16),
    ):
        began = start - timedelta(days=first - 1)
        for day in range(days - 1):
            span = began + timedelta(days=day)
            db.outages.save_span(
                WatchSpan(id=new_id(), scenario_id=scenario.id, started_at=format_utc(span),
                          ended_at=format_utc(span + timedelta(hours=23)), medium=Medium.ETHERNET)
            )  # fmt: skip
        for outage in _outages(rng, scenario, began, days - 1, falls):
            db.outages.save(outage)
    for days_ago, title, whose in (
        (SWITCHED - 1, tr("Troca de operadora"), None),
        (ROUTER_AT - 1, tr("Troquei o roteador"), b.id),
    ):
        at = format_utc(start.replace(hour=0) - timedelta(days=days_ago))
        db.milestones.save(
            Milestone(id=new_id(), scenario_id=whose, at=at, title=title, created_at=at,
                      updated_at=at)
        )  # fmt: skip


def create(path: Path, *, per_day: int = PER_DAY) -> Path:
    """A new example, in the place of an old one."""
    for name in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        name.unlink(missing_ok=True)
    with Database.open(path) as db:
        fill(db, per_day=per_day)
    return path


__all__ = ["create", "draw_home", "fill"]
