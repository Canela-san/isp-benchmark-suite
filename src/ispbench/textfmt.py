"""Numbers and times written the Brazilian way: "486,2 Mbps", "31 ms", "17/12 às 22:14".

Shared by the command line and the reports. An absent value is a dash, never 0.
"""

from __future__ import annotations

from datetime import datetime

DASH = "—"


def number(value: float | None, digits: int = 1) -> str:
    if value is None:
        return DASH
    text = f"{value:,.{digits}f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def mbps(value: float | None) -> str:
    if value is None:
        return DASH
    digits = 0 if value >= 100 else 1
    return f"{number(value, digits)} Mbps"


def ms(value: float | None) -> str:
    if value is None:
        return DASH
    digits = 0 if value >= 100 else 1
    return f"{number(value, digits)} ms"


def pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return DASH
    if value == 0:
        return "0%"
    return f"{number(value, digits)}%"


def seconds(value: float | None) -> str:
    if value is None:
        return DASH
    if value < 60:
        return f"{number(value, 0)} s"
    minutes, rest = divmod(round(value), 60)
    if minutes < 60:
        return f"{minutes} min {rest:02d} s" if rest else f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


def when(moment: datetime, *, year: bool = False) -> str:
    pattern = "%d/%m/%Y às %H:%M" if year else "%d/%m às %H:%M"
    return moment.strftime(pattern)


def unit(value: float | None, unit_name: str) -> str:
    """Format by unit name: ``Mbps``, ``ms``, ``%`` or ``s``."""
    match unit_name:
        case "Mbps":
            return mbps(value)
        case "ms":
            return ms(value)
        case "%":
            return pct(value)
        case "s":
            return seconds(value)
    return number(value)


def short_id(value: str) -> str:
    """The last 8 characters of a UUIDv7: the random part, so short ids rarely collide."""
    return value.replace("-", "")[-8:]
