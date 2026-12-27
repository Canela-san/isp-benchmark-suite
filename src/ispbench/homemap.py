"""What the map of a home shows: the places measured, the number of each one and the scale of the
colors (docs/metodologia.md, "Mapa da casa"). No Qt: the screen only draws it."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from ispbench import textfmt
from ispbench.analysis.heatmap import Ground, Heat, Sample, heat
from ispbench.domain import FloorPlan, RunStatus
from ispbench.domain.floorplan import (
    Point,
    RoomLabel,
    door_at,
    nearest_room,
    rectangle,
    with_walls,
)
from ispbench.environment import signal_of
from ispbench.i18n import N_, tr
from ispbench.services import Measured

SAME_SPOT_M = 0.35
"""Two measurements this close are of the same place."""


def _dbm(value: float | None) -> str:
    if value is None:
        return textfmt.DASH
    return textfmt.number(value, 0).replace("-", "\N{MINUS SIGN}") + " dBm"


@dataclass(frozen=True, slots=True)
class MapMetric:
    id: str
    name: str
    of: Callable[[Measured], float | None]
    text: Callable[[float | None], str]
    ends: tuple[float, float] | None = None
    """The worst and the best of the scale, when they are always the same."""
    less_is_better: bool = False

    def scale(self, values: Sequence[float]) -> tuple[float, float]:
        """The worst and the best end. A speed starts from zero: a home where every room is fast
        has to look like one."""
        if self.ends is not None:
            return self.ends
        top = max(values, default=0.0)
        return (max(top, 10.0), 0.0) if self.less_is_better else (0.0, max(top, 1.0))

    def end(self, value: float) -> str:
        """An end of the scale in words: ``0 Mbps``, not ``0,0 Mbps``."""
        return f"0 {self.text(0.0).split()[-1]}" if value == 0 else self.text(value)

    def share(self, value: float, scale: tuple[float, float]) -> float:
        worst, best = scale
        return max(0.0, min(1.0, (value - worst) / (best - worst)))


METRICS = (
    MapMetric("signal", N_("Sinal do Wi-Fi"), lambda m: signal_of(m.run), _dbm, (-85.0, -45.0)),
    MapMetric("download", N_("Download"), lambda m: m.metrics.download_mbps, textfmt.mbps),
    MapMetric("upload", N_("Upload"), lambda m: m.metrics.upload_mbps, textfmt.mbps),
    MapMetric(
        "gateway",
        N_("Ping até o roteador"),
        lambda m: m.metrics.gateway_ms,
        textfmt.ms,
        less_is_better=True,
    ),
)


@dataclass(frozen=True, slots=True)
class Place:
    """Somewhere in the home, with the runs made there, newest first."""

    at: Point
    room: str | None
    exact: bool
    """False: the person only said the room, so it stands where its name is."""
    items: tuple[Measured, ...]

    def value(self, metric: MapMetric) -> float | None:
        known = [v for m in self.items if (v := metric.of(m)) is not None]
        return statistics.median(known) if known else None


def places(plan: FloorPlan, items: Sequence[Measured]) -> tuple[list[Place], dict[str, int]]:
    """Where on the plan each run (newest first) was made, and how many are of rooms the plan does
    not have. A room with a spot measured does not need the ones that only say its name."""
    groups: list[tuple[Point, list[Measured]]] = []
    by_room: dict[str, list[Measured]] = defaultdict(list)
    for item in items:
        run = item.run
        if run.status in (RunStatus.CANCELLED, RunStatus.FAILED):
            continue
        if run.spot is not None and run.plan_id == plan.id:
            spot = run.spot
            near = next((g for g in groups if math.dist(g[0], spot) <= SAME_SPOT_M), None)
            if near is None:
                groups.append((spot, [item]))
            else:
                near[1].append(item)
        elif run.room is not None:
            by_room[run.room].append(item)
    found = [Place(at, runs[0].run.room, True, tuple(runs)) for at, runs in groups]
    covered = {p.room.casefold() for p in found if p.room}
    names = {room.name.casefold(): room for room in reversed(plan.rooms)}
    missing: dict[str, int] = {}
    for name, runs in by_room.items():
        room = names.get(name.casefold())
        if room is None:
            missing[name] = len(runs)
        elif name.casefold() not in covered:
            found.append(Place(room.at, room.name, False, tuple(runs)))
    return found, missing


def room_at(ground: Ground, point: Point) -> str | None:
    """The room of a place: the one its walls close, or else the nearest name."""
    if ground.inside is None:
        return nearest_room(ground.plan, point)
    return ground.room_name(point)


def example() -> tuple[FloorPlan, list[Sample]]:
    """A small home already measured, to show what the map is before there is one. The numbers are
    made up, and the screen says so."""
    rooms = {
        "Sala": ((0.0, 0.0), (5.0, 4.0)),
        "Cozinha": ((0.0, 4.0), (5.0, 7.0)),
        "Quarto": ((5.0, 0.0), (9.0, 7.0)),
    }
    plan = FloorPlan(id="example", title="?", created_at="", updated_at="")
    names = []
    for name, (a, b) in rooms.items():
        plan = with_walls(plan, rectangle(a, b))
        names.append(RoomLabel(tr(name), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)))
    doors = [door_at(plan, at) for at in ((3.4, 4.0), (5.0, 2.6))]
    plan = replace(plan, doors=tuple(d for d in doors if d), rooms=tuple(names), router=(0.9, 0.8))
    at = ((1.2, 2.6), (4.0, 1.0), (1.2, 5.9), (6.2, 1.2), (7.9, 5.8))
    return plan, [Sample(p, v) for p, v in zip(at, (-44, -52, -63, -66, -80), strict=True)]


def color(ground: Ground, found: Sequence[Place], metric: MapMetric) -> Heat | None:
    samples = [Sample(p.at, v) for p in found if (v := p.value(metric)) is not None]
    return heat(ground, samples) if samples else None


__all__ = ["METRICS", "MapMetric", "Place", "color", "example", "places", "room_at"]
