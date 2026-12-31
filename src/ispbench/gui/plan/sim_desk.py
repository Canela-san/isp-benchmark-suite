"""What is being tried in the simulation: the devices of the home where the person put them, and
which band and which number the colors show. Nothing here changes the plan until they ask."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from ispbench import simulation as sim
from ispbench.analysis.heatmap import Ground
from ispbench.domain import FloorPlan
from ispbench.domain import plan_edit as edit
from ispbench.domain.floorplan import Point, to_mm
from ispbench.homemap import Place
from ispbench.i18n import tr
from ispbench.simulation import Source

MOST = 4
"""Devices to try: with more, the colors that tell them apart run out."""


@dataclass(frozen=True, slots=True)
class Asked:
    """One picture of the simulation."""

    sources: tuple[Source, ...]
    today: tuple[Source, ...]
    """As the plan has them."""
    band: str
    layer: str
    """``signal``, ``speed`` or ``nodes``."""
    found: tuple[Place, ...] = ()
    """What was measured by Wi-Fi, in any band."""


class SimDesk(QObject):
    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.plan: FloorPlan | None = None
        self.floor = ""
        self.found: tuple[Place, ...] = ()
        self.today: tuple[Source, ...] = ()
        self.sources: tuple[Source, ...] = ()
        self.chosen = ""
        self.band = "5"
        self._band_picked = False
        self.layer = "signal"
        self.guessed = False
        """The plan has no router, and the app put one where it seems to be."""

    def take(self, plan: FloorPlan, floor: str, found: Sequence[Place]) -> None:
        """What was tried stays while the devices drawn are the same."""
        today = sim.sources_of(plan)
        same = self.plan is not None and self.plan.id == plan.id and today == self.today
        same = same and all(s.floor in {f.id for f in plan.floors} for s in self.sources)
        self.plan, self.floor, self.found = plan, floor, tuple(found)
        if found and not self._band_picked:  # the one this home was measured in
            bands = [sim.band_of_place(p) for p in found]
            self.band = max(set(bands), key=bands.count)
        if same and self.sources:
            return
        self.today = self.sources = today
        self.guessed = not today
        if not today:
            ground = Ground.of(plan, floor=floor, materials=False)
            at = sim.likely_router(plan, floor, ground, found) if ground is not None else (1.0, 1.0)
            self.sources = (Source("new1", (round(at[0], 2), round(at[1], 2)), floor),)
        self.chosen = self.sources[0].id
        if self.layer == "nodes":
            self.layer = "signal"

    @property
    def moved(self) -> bool:
        return self.sources != self.today

    @property
    def here(self) -> list[Source]:
        return [s for s in self.sources if s.floor == self.floor]

    def asked(self) -> Asked:
        return Asked(self.sources, self.today, self.band, self.layer, self.found)

    def name(self, source: Source) -> str:
        if source.name:
            return source.name
        number = [s.id for s in self.sources].index(source.id) + 1
        if source.kind == "router" and number == 1:
            return tr("Roteador")
        return tr("Aparelho {n}").format(n=number)

    # --- trying ---------------------------------------------------------------------------------

    def choose(self, name: str) -> None:
        if name != self.chosen and any(s.id == name for s in self.sources):
            self.chosen = name
            self.changed.emit()

    def move(self, name: str, at: Point) -> None:
        self.chosen = name
        self.sources = tuple(replace(s, at=at, floor=self.floor) if s.id == name else s
                             for s in self.sources)  # fmt: skip
        self.changed.emit()

    def add(self) -> bool:
        """One more, where it does the most. ``False`` when it would not help."""
        if self.plan is None or len(self.sources) >= MOST:
            return False
        used = {s.id for s in self.sources}
        name = next(f"new{n}" for n in range(1, MOST + 2) if f"new{n}" not in used)
        best = self._best(name)
        ground = Ground.of(self.plan, floor=self.floor, materials=False)
        if best is not None:
            at = best[0]
        elif ground is not None and ground.cells_inside:
            at = ground.center(ground.cells_inside[len(ground.cells_inside) // 2])
            at = round(at[0], 2), round(at[1], 2)
        else:
            return False
        self.sources = (*self.sources, Source(name, at, self.floor, "repeater"))
        self.chosen = name
        self.changed.emit()
        return best is not None

    def drop(self, name: str) -> None:
        if len(self.sources) > 1:
            self.sources = tuple(s for s in self.sources if s.id != name)
            if self.chosen == name:
                self.chosen = self.sources[0].id
            if len(self.sources) == 1 and self.layer == "nodes":
                self.layer = "signal"
            self.changed.emit()

    def to_best(self) -> bool:
        """The chosen one where it does the most. ``False``: it already is."""
        best = self._best(self.chosen)
        if best is None:
            return False
        self.move(self.chosen, best[0])
        return True

    def back(self) -> None:
        self.sources = ()
        if self.plan is not None:
            self.take(self.plan, self.floor, self.found)
        self.changed.emit()

    def show(self, *, layer: str) -> None:
        self.layer = layer
        self.changed.emit()

    def pick_band(self, band: str) -> None:
        self.band, self._band_picked = band, True
        self.changed.emit()

    def _best(self, name: str) -> tuple[Point, float] | None:
        if self.plan is None:
            return None
        ground = Ground.of(self.plan, floor=self.floor, materials=False)
        if ground is None:
            return None
        air = sim.air_of(self.plan, self.found, self.band, self.today or self.sources)
        return sim.best_place(self.plan, self.floor, ground, air, self.sources, name)

    # --- keeping --------------------------------------------------------------------------------

    def kept(self) -> FloorPlan | None:
        """The plan with the devices where they were tried."""
        plan = self.plan
        if plan is None or not self.moved:
            return None
        tried = {s.id: s for s in self.sources}
        drawn = {s.id: s for s in self.today}
        for floor in plan.floors:
            stay = []
            for device in floor.devices:
                now = tried.get(device.id)
                if device.id in drawn and (now is None or now.floor != floor.id):
                    continue
                stay.append(device if now is None or now == drawn.get(device.id)
                            else replace(device, at=to_mm(now.at)))  # fmt: skip
            made = replace(floor, devices=tuple(stay))
            for source in self.sources:
                before = drawn.get(source.id)
                if source.floor == floor.id and (before is None or before.floor != floor.id):
                    made = edit.with_device(made, source.kind, to_mm(source.at), source.name)
            plan = plan.with_floor(made)
        return plan


__all__ = ["MOST", "Asked", "SimDesk"]
