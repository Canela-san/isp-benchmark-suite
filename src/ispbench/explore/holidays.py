"""The national holidays of Brazil: on them, people use the internet as on a weekend."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

FIXED = ((1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (12, 25))
BLACK_AWARENESS = (11, 20)
"""National since the law 14.759, of December 2023."""
ZONES = frozenset(
    f"America/{city}"
    for city in (
        "Araguaina", "Bahia", "Belem", "Boa_Vista", "Campo_Grande", "Cuiaba", "Eirunepe",
        "Fortaleza", "Maceio", "Manaus", "Noronha", "Porto_Velho", "Recife", "Rio_Branco",
        "Santarem", "Sao_Paulo",
    )
)  # fmt: skip


def easter(year: int) -> date:
    """The anonymous Gregorian algorithm (Meeus)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


@lru_cache(maxsize=64)
def of_year(year: int) -> frozenset[date]:
    days = {date(year, month, day) for month, day in FIXED}
    days.add(easter(year) - timedelta(days=2))  # Good Friday
    if year >= 2024:
        days.add(date(year, *BLACK_AWARENESS))
    return frozenset(days)


def is_holiday(day: date, zone: str) -> bool:
    return zone in ZONES and day in of_year(day.year)


__all__ = ["easter", "is_holiday", "of_year"]
