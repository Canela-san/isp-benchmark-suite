"""What appears on the drawing. Three levels ready, and each thing on and off by itself."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ispbench.i18n import N_

NAMES, ROOM_VALUES, SPOTS, SPOT_VALUES = "names", "room_values", "spots", "spot_values"
MEASURES, AREAS, DEVICES, OPENINGS = "measures", "areas", "devices", "openings"
THINGS, NOTES, GRID, HINTS = "things", "notes", "grid", "hints"
PLAIN = "plain"
"""As an architect draws it: without the colors of the furniture and of the floors."""

ON_MAP = (
    (NAMES, N_("Nomes dos cômodos")), (ROOM_VALUES, N_("Um número por cômodo")),
    (SPOTS, N_("Pontos medidos")), (SPOT_VALUES, N_("Número de cada ponto")),
    (HINTS, N_("Onde medir")), (MEASURES, N_("Medidas das paredes")), (AREAS, N_("Áreas em m²")),
    (DEVICES, N_("Roteador e aparelhos")), (OPENINGS, N_("Portas e janelas")),
    (THINGS, N_("Móveis")), (NOTES, N_("Anotações e cotas")), (GRID, N_("Grade e réguas")),
)  # fmt: skip
ON_PLAN = (
    *(p for p in ON_MAP if p[0] not in (ROOM_VALUES, SPOT_VALUES, HINTS)),
    (PLAIN, N_("Sem cores, só as linhas")),
)
TEXTS = frozenset({NAMES, ROOM_VALUES, SPOT_VALUES, MEASURES, AREAS, NOTES, HINTS})

LEVELS = (("clean", N_("Limpo")), ("usual", N_("Essencial")), ("all", N_("Tudo")))
_MAP = {
    "clean": frozenset({OPENINGS}),
    "usual": frozenset({NAMES, ROOM_VALUES, SPOTS, DEVICES, OPENINGS, HINTS}),
    "all": frozenset(key for key, _ in ON_MAP),
}
_PLAN = {
    "clean": frozenset({OPENINGS, GRID}),
    "usual": frozenset({NAMES, MEASURES, DEVICES, OPENINGS, THINGS, GRID, NOTES}),
    "all": frozenset(key for key, _ in ON_PLAN) - {PLAIN},
}
SIZES = ((0.85, N_("Menor")), (1.0, N_("Normal")), (1.25, N_("Maior")))


@dataclass(frozen=True, slots=True)
class Showing:
    on: frozenset[str] = _MAP["usual"]
    size: float = 1.0
    """Of the words, against the usual."""

    def __contains__(self, key: str) -> bool:
        return key in self.on

    def with_(self, key: str, shown: bool) -> Showing:
        return replace(self, on=self.on | {key} if shown else self.on - {key})

    @property
    def quiet(self) -> Showing:
        """The same without a word."""
        return replace(self, on=self.on - TEXTS)

    def text(self) -> str:
        """To keep in the settings."""
        return ",".join([f"size={self.size:g}", *sorted(self.on)])


def level(name: str, *, plan: bool = False, size: float = 1.0) -> Showing:
    return Showing((_PLAN if plan else _MAP)[name], size)


def level_of(showing: Showing, *, plan: bool = False) -> str:
    """The name of the level it is, or nothing when the person made their own."""
    levels = _PLAN if plan else _MAP
    return next((name for name, on in levels.items() if on == showing.on), "")


def read(text: str, *, plan: bool = False) -> Showing:
    """What ``text()`` wrote; the usual one for anything else."""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        return level("usual", plan=plan)
    known = {key for key, _ in (*ON_MAP, *ON_PLAN)}
    size = 1.0
    for part in parts:
        if part.startswith("size="):
            wanted = part.removeprefix("size=")
            size = next((s for s, _ in SIZES if f"{s:g}" == wanted), 1.0)
    return Showing(frozenset(p for p in parts if p in known), size)


__all__ = [
    "AREAS", "DEVICES", "GRID", "HINTS", "LEVELS", "MEASURES", "NAMES", "NOTES", "ON_MAP",
    "ON_PLAN", "OPENINGS", "PLAIN", "ROOM_VALUES", "SIZES", "SPOTS", "SPOT_VALUES", "THINGS",
    "Showing", "level", "level_of", "read",
]  # fmt: skip
