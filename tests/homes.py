"""A home to draw and to measure in tests and in the screenshots: five rooms, the router in the
living room, and what the Wi-Fi gives at each spot."""

from __future__ import annotations

import asyncio
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from ispbench.domain import FloorPlan, Medium, Profile, RunBundle, Scenario
from ispbench.domain.clock import format_utc
from ispbench.domain.floorplan import (
    Point,
    RoomLabel,
    door_at,
    rectangle,
    settle,
    with_walls,
)
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.simnet import SimConfig, SimLink, SimNetwork
from tests.factories import NOW

ROOMS: dict[str, tuple[Point, Point]] = {
    "Sala": ((0, 0), (5.5, 4.5)),
    "Cozinha": ((0, 4.5), (3.5, 8)),
    "Banheiro": ((3.5, 4.5), (5.5, 8)),
    "Quarto": ((5.5, 0), (9.5, 4)),
    "Escritório": ((5.5, 4), (9.5, 8)),
}
DOORS: tuple[Point, ...] = ((1.6, 4.5), (4.2, 4.5), (5.5, 3.2), (5.5, 6.6), (0, 2.6))
ROUTER: Point = (1.0, 0.7)


def draw_home(plan_id: str = "casa", title: str = "Casa") -> FloorPlan:
    plan = FloorPlan(id=plan_id, title=title, created_at=NOW, updated_at=NOW)
    names = []
    for name, (a, b) in ROOMS.items():
        plan = with_walls(plan, settle(plan, rectangle(a, b)))
        names.append(RoomLabel(name, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)))
    doors = tuple(d for at in DOORS if (d := door_at(plan, at)) is not None)
    return replace(plan, doors=doors, rooms=tuple(names), router=ROUTER)


def config_at(spot: Point, seed: int = 0) -> SimConfig:
    """Farther from the router, less signal and less speed."""
    far = math.dist(spot, ROUTER)
    base = SimConfig()
    assert base.wifi is not None
    return replace(
        base,
        seed=seed,
        medium=Medium.WIFI,
        wifi=replace(base.wifi, rssi_dbm=round(-38 - 4.4 * far)),
        download_mbps=max(12.0, 480 - 47 * far),
        upload_mbps=max(5.0, 210 - 20 * far),
        gateway=SimLink(1.5 + 0.7 * far, 0.4),
        bufferbloat_ms=4.0,
    )


def measure_at(
    scenario: Scenario, places: list[tuple[Point | None, str | None]], *, hours: float = 1.0
) -> list[RunBundle]:
    """One sweep at each place, the last one the newest."""
    spec = PROFILES[Profile.SWEEP].scaled(0.02)

    async def every() -> list[RunBundle]:
        runs = []
        for index, (spot, room) in enumerate(places):
            low, high = ROOMS.get(room or "", ((4.0, 4.0), (4.0, 4.0)))
            center = ((low[0] + high[0]) / 2, (low[1] + high[1]) / 2)
            kit = SimNetwork(config_at(spot or center, seed=index)).toolkit()
            runs.append(Runner(kit, spec, scenario, room=room, spot=spot).run())
        return list(await asyncio.gather(*runs))

    start = datetime.now(UTC) - timedelta(hours=hours)
    return [
        replace(b, run=replace(b.run, started_at=format_utc(start + timedelta(minutes=2 * i))))
        for i, b in enumerate(asyncio.run(every()))
    ]


SWEEP: list[tuple[Point | None, str | None]] = [
    ((1.2, 2.2), "Sala"),
    ((4.4, 1.2), "Sala"),
    ((3.8, 3.6), "Sala"),
    ((1.2, 6.6), "Cozinha"),
    ((4.5, 6.6), "Banheiro"),
    ((6.6, 1.0), "Quarto"),
    ((8.4, 2.9), "Quarto"),
    ((6.7, 7.0), "Escritório"),
    ((8.6, 5.0), "Escritório"),
]
