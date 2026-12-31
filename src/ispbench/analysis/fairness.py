"""Whether two connections can be compared, and what is missing (docs/metodologia.md, "Comparação
guiada"). Each check looks at one thing that could explain a difference by itself."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ispbench.analysis.compare import MIN_DAYS, PERIOD_GAP
from ispbench.analysis.periods import Period, distance
from ispbench.i18n import tr, trn

GOOD_DAYS = 7
"""A whole week on each side, so that both have a weekend."""
NEWEST_DAYS = 45
"""Measured longer apart than this, much may have changed besides the ISP."""


class State(StrEnum):
    OK = "ok"
    WARN = "warn"
    """It can go on, but the difference may come from this."""
    MISSING = "missing"
    """Without this there is no comparison."""


@dataclass(frozen=True, slots=True)
class Facts:
    """What matters of a side, whatever its numbers."""

    name: str
    runs: int = 0
    days: int = 0
    cable: int = 0
    wifi: int = 0
    computers: frozenset[str] = frozenset()
    providers: frozenset[str] = frozenset()
    versions: frozenset[int] = frozenset()
    hours: tuple[tuple[Period, float], ...] = ()
    weekend: bool = False
    held_back: float = 0.0
    """Share of the speed tests that the port or the Wi-Fi held back."""
    first: str = ""
    last: str = ""
    """Local dates, ``YYYY-MM-DD``."""


@dataclass(frozen=True, slots=True)
class Check:
    key: str
    state: State
    title: str
    text: str


@dataclass(frozen=True, slots=True)
class Step:
    """The next thing to do."""

    kind: str
    """``measure``, ``cable``, ``week``, ``hours``, ``settle`` or ``done``."""
    side: int
    """0 or 1: whose turn it is; -1 for both."""
    text: str
    days: int = 0


@dataclass(frozen=True, slots=True)
class Guide:
    checks: tuple[Check, ...]
    step: Step
    left: tuple[int, int]
    """Days each side still needs."""

    @property
    def ready(self) -> bool:
        return all(c.state is not State.MISSING for c in self.checks)

    @property
    def fair(self) -> bool:
        return all(c.state is State.OK for c in self.checks)

    def of(self, key: str) -> Check:
        return next(c for c in self.checks if c.key == key)


def _days_text(count: int) -> str:
    return trn("mais {n} dia", "mais {n} dias", count).format(n=count)


def _cable(sides: Sequence[Facts]) -> Check:
    title = tr("Os dois por cabo")
    on_wifi = [s.name for s in sides if s.runs and not s.cable]
    if on_wifi:
        text = tr(
            "{name} só tem medições por Wi-Fi. O Wi-Fi muda com a distância e os vizinhos, e "
            "esconde a operadora."
        ).format(name=tr(" e ").join(on_wifi))
        return Check("cable", State.WARN, title, text)
    if any(s.wifi for s in sides):
        return Check("cable", State.OK, title,
                     tr("Só as medições por cabo entram na conta."))  # fmt: skip
    return Check("cable", State.OK, title, tr("O Wi-Fi não atrapalha a conta."))


def _computer(a: Facts, b: Facts) -> Check:
    title = tr("O mesmo computador")
    if a.computers and b.computers and not a.computers & b.computers:
        return Check("computer", State.WARN, title, tr(
            "Cada lado foi medido por um computador. Um mais lento pode segurar a velocidade. Se "
            "der, leve o mesmo para as duas casas."
        ))  # fmt: skip
    return Check("computer", State.OK, title, tr("Uma placa mais lenta não explica a diferença."))


def _method(a: Facts, b: Facts) -> Check:
    title = tr("O mesmo teste")
    if len(a.providers | b.providers) > 1 or len(a.versions | b.versions) > 1:
        return Check("method", State.WARN, title, tr(
            "As velocidades vieram de testes diferentes, e cada um dá números próprios."
        ))  # fmt: skip
    return Check("method", State.OK, title, tr("As contas são as mesmas nos dois lados."))


def _hours(a: Facts, b: Facts) -> Check:
    title = tr("Os mesmos horários")
    if a.runs and b.runs and distance(dict(a.hours), dict(b.hours)) > PERIOD_GAP:
        return Check("hours", State.WARN, title, tr(
            "Um lado foi medido mais à noite, ou mais de dia, do que o outro. Use a mesma "
            "campanha nos dois."
        ))  # fmt: skip
    return Check("hours", State.OK, title, tr("O horário de pico pesa igual nos dois."))


def _apart(a: Facts, b: Facts) -> Check:
    title = tr("Na mesma época")
    if a.last and b.last:
        spans = [(date.fromisoformat(s.first), date.fromisoformat(s.last)) for s in (a, b)]
        gap = max(spans[0][0], spans[1][0]) - min(spans[0][1], spans[1][1])
        if gap.days > NEWEST_DAYS:
            return Check("apart", State.WARN, title, tr(
                "Há {n} dias entre um lado e o outro. A operadora pode ter mudado nesse tempo."
            ).format(n=gap.days))  # fmt: skip
    return Check("apart", State.OK, title, tr("Nada de meses entre um lado e o outro."))


def _free(sides: Sequence[Facts]) -> Check:
    title = tr("Nada segurando a velocidade")
    held = [s.name for s in sides if s.held_back > 0.2]
    if held:
        return Check("free", State.WARN, title, tr(
            "Em {name}, a porta do cabo ou o Wi-Fi chegou ao limite. A operadora pode entregar "
            "mais do que aparece."
        ).format(name=tr(" e ").join(held)))  # fmt: skip
    return Check("free", State.OK, title, tr("O cabo e a porta dão conta do plano."))


def _enough(sides: Sequence[Facts], left: tuple[int, int]) -> Check:
    title = tr("Dias suficientes")
    if not any(left):
        return Check("days", State.OK, title, tr("{a} dias em {name_a} e {b} em {name_b}.").format(
            a=sides[0].days, name_a=sides[0].name, b=sides[1].days, name_b=sides[1].name
        ))  # fmt: skip
    need = [f"{_days_text(n)} ({s.name})" for s, n in zip(sides, left, strict=True) if n]
    state = State.MISSING if min(s.days for s in sides) < MIN_DAYS else State.WARN
    text = tr("Falta medir: {what}.").format(what=", ".join(need))
    return Check("days", state, title, text)


def _step(sides: Sequence[Facts], left: tuple[int, int], settle: int | None) -> Step:
    never = [i for i, s in enumerate(sides) if not s.runs]
    if never:
        side = never[0]
        return Step("measure", side, tr("Meça {name} pela primeira vez.").format(
            name=sides[side].name), left[side])  # fmt: skip
    if any(left):
        side = 0 if left[0] >= left[1] else 1
        what = _days_text(left[side])
        text = tr("Meça {what} por cabo em {name}.") if sides[side].cable else tr(
            "Meça {what} em {name}.")  # fmt: skip
        return Step("week", side, text.format(what=what, name=sides[side].name), left[side])
    if settle:
        return Step("settle", -1, tr(
            "Os dois estão perto um do outro. Com cerca de {n} dias de cada lado deve dar para "
            "separar."
        ).format(n=settle), settle)  # fmt: skip
    return Step("done", -1, tr("Já dá para decidir."))


def guide(a: Facts, b: Facts, *, settle: int | None = None) -> Guide:
    """``settle``: days of each side for the numbers that are still in doubt."""
    sides = (a, b)
    left = tuple(max(0, GOOD_DAYS - s.days) for s in sides)
    pair = (left[0], left[1])
    checks = (
        _enough(sides, pair), _cable(sides), _hours(a, b), _computer(a, b), _method(a, b),
        _free(sides), _apart(a, b),
    )  # fmt: skip
    return Guide(checks, _step(sides, pair, settle), pair)


__all__ = ["GOOD_DAYS", "Check", "Facts", "Guide", "State", "Step", "guide"]
