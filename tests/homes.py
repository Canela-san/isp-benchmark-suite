"""A home to draw and to measure in tests and in the screenshots: five rooms, the router in the
living room, and what the Wi-Fi gives at each spot."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from ispbench.analysis.metrics import RunMetrics
from ispbench.domain import (
    FloorPlan,
    Medium,
    Profile,
    Run,
    RunBundle,
    RunStatus,
    Scenario,
    Trigger,
)
from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.clock import format_utc
from ispbench.domain.floorplan import Floor, Point, to_mm
from ispbench.homemap import Place, room_at
from ispbench.measured import Measured, Seen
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
    floor = Floor(id="f1")
    for name, corners in ROOMS.items():
        a, b = (to_mm(p) for p in corners)
        floor = edit.with_walls(floor, edit.settle(floor, edit.rectangle(a, b)))
        floor = edit.with_room(floor, ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2), name)
    for at in map(to_mm, DOORS):
        wall = min(floor.walls, key=lambda w: shapes.off_line(at, *floor.ends(w)))
        floor = edit.with_opening(floor, wall.id, "door", math.dist(floor.ends(wall)[0], at))
    floor = edit.with_device(floor, "router", to_mm(ROUTER))
    return FloorPlan(id=plan_id, title=title, floors=(floor,), created_at=NOW, updated_at=NOW)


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
    # All in the same hour: the analysis leaves out the hours that only some of the rooms have.
    start = start.replace(minute=min(start.minute, 59 - 2 * len(places)))
    return [
        replace(b, run=replace(b.run, started_at=format_utc(start + timedelta(minutes=2 * i))))
        for i, b in enumerate(asyncio.run(every()))
    ]


def by_cable(bundle: RunBundle) -> RunBundle:
    """The same run, as if the computer had been on the cable."""
    run = replace(bundle.run, iface_kind=Medium.ETHERNET, link_mbps=1000.0, wifi_standard=None,
                  wifi_freq_mhz=None, wifi_channel=None, wifi_width_mhz=None, wifi_rssi_dbm=None,
                  wifi_tx_mbps=None, wifi_rx_mbps=None, context={})  # fmt: skip
    return replace(bundle, run=run)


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


def spots_with_signal(plan: FloorPlan, signal: Callable[[Point], float]) -> list[Place]:
    """Three spots in each room, with a signal and nothing else."""
    floor = plan.floors[0]
    found = []
    for (left, top), (right, bottom) in ROOMS.values():
        for x, y in ((0.2, 0.25), (0.75, 0.4), (0.4, 0.8)):
            at = (left + x * (right - left), top + y * (bottom - top))
            name = f"{at[0]:.2f}-{at[1]:.2f}"
            run = Run(id=name, scenario_id="s", profile=Profile.SWEEP, trigger=Trigger.MANUAL,
                      status=RunStatus.OK, started_at=NOW, local_tz="UTC", app_version="0",
                      method_version=1, iface_kind=Medium.WIFI)  # fmt: skip
            metrics = RunMetrics(name, "s", NOW, datetime(2026, 12, 1, tzinfo=UTC), 1)
            item = Measured(run, metrics, Seen(signal_dbm=signal(at)))
            found.append(Place(at, room_at(floor, at), True, (item,), floor.id))
    return found
