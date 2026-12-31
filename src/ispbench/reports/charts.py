"""Static SVG charts for the report: no JavaScript, no external files, they print well.

The week grid is the project's visual signature: each dot is one hour of the week, and a faded
dot is an hour where the connection was worse (or had too few runs to say).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from html import escape

from ispbench import textfmt
from ispbench.i18n import N_, tr

INK = "#18223A"
YELLOW = "#FFC21A"
GRAPHITE = "#4A5468"
LINE = "#D9DDE4"
PAPER = "#F6F7F9"
WEEKDAYS = (N_("Seg"), N_("Ter"), N_("Qua"), N_("Qui"), N_("Sex"), N_("Sáb"), N_("Dom"))


@dataclass(frozen=True, slots=True)
class Series:
    label: str
    points: tuple[tuple[datetime, float], ...]
    color: str
    dashed: bool = False


def _nice_step(span: float, target_ticks: int = 4) -> float:
    if span <= 0:
        return 1.0
    raw = span / target_ticks
    magnitude = float(10 ** math.floor(math.log10(raw)))
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * magnitude:
            return factor * magnitude
    return 10 * magnitude


def timeline(
    series: Sequence[Series],
    unit: str,
    *,
    width: int = 720,
    height: int = 220,
    zero: bool = True,
    title: str = "",
    marks: Sequence[tuple[datetime, str]] = (),
) -> str:
    """Values over time: one dot per run, joined by a thin line. ``marks``: what happened when."""
    points = [p for s in series for p in s.points]
    if not points:
        return ""
    left, right, top, bottom = 56, 16, 30, 32
    xs = [p[0].timestamp() for p in points]
    ys = [p[1] for p in points]
    x0, x1 = min(xs), max(xs)
    if x1 - x0 < 3600:
        x0, x1 = x0 - 1800, x1 + 1800
    y_low = 0.0 if zero else min(ys)
    y_high = max(ys) if max(ys) > y_low else y_low + 1
    step = _nice_step(y_high - y_low)
    y_low = math.floor(y_low / step) * step
    y_high = math.ceil(y_high / step) * step
    plot_w, plot_h = width - left - right, height - top - bottom

    def px(t: float) -> float:
        return left + (t - x0) / (x1 - x0) * plot_w

    def py(v: float) -> float:
        return top + (1 - (v - y_low) / (y_high - y_low)) * plot_h

    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
        f'aria-label="{escape(title)}" class="chart">'
    ]
    tick = y_low
    while tick <= y_high + step / 2:
        y = py(tick)
        parts.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{LINE}"/>'
        )
        parts.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" class="tick">'
            f"{escape(textfmt.number(tick, 0 if step >= 1 else 1))}</text>"
        )
        tick += step
    parts.append(
        f'<text x="{left - 8}" y="12" text-anchor="end" class="tick">{escape(unit)}</text>'
    )
    ticks = _date_ticks(x0, x1, points[0][0].tzinfo)
    for index, (label, t) in enumerate(ticks):
        anchor = "start" if index == 0 else "end" if index == len(ticks) - 1 else "middle"
        parts.append(
            f'<text x="{px(t):.1f}" y="{height - 8}" text-anchor="{anchor}" class="tick">'
            f"{label}</text>"
        )
    for moment, name in marks:
        if not x0 <= moment.timestamp() <= x1:
            continue
        x = px(moment.timestamp())
        late = x + 6.5 * len(name) > width - right  # no room after it
        parts.append(
            f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{height - bottom}" '
            f'stroke="#7A869E" stroke-dasharray="3 3"/>'
            f'<text x="{x + (-6 if late else 6):.1f}" y="{top - 8}" '
            f'text-anchor="{"end" if late else "start"}" class="tick">{escape(name)}</text>'
        )
    for s in series:
        ordered = sorted(s.points)
        if len(ordered) > 1:
            path = " ".join(
                f"{'M' if i == 0 else 'L'}{px(p[0].timestamp()):.1f} {py(p[1]):.1f}"
                for i, p in enumerate(ordered)
            )
            dash = ' stroke-dasharray="4 4"' if s.dashed else ""
            parts.append(
                f'<path d="{path}" fill="none" stroke="{s.color}" stroke-width="1.5" '
                f'stroke-opacity="0.45"{dash}/>'
            )
        for moment, value in ordered:
            parts.append(
                f'<circle cx="{px(moment.timestamp()):.1f}" cy="{py(value):.1f}" r="3.5" '
                f'fill="{s.color}"><title>{escape(textfmt.when(moment, year=True))}: '
                f"{escape(textfmt.unit(value, unit))}</title></circle>"
            )
    parts.append("</svg>")
    return "".join(parts)


def _date_ticks(x0: float, x1: float, zone: tzinfo | None) -> list[tuple[str, float]]:
    count = 5
    ticks = []
    for i in range(count):
        t = x0 + (x1 - x0) * i / (count - 1)
        moment = datetime.fromtimestamp(t, zone or UTC)
        span_days = (x1 - x0) / 86400
        label = (
            textfmt.day(moment)
            if span_days >= 2
            else f"{textfmt.day(moment)} {textfmt.clock(moment)}"
        )
        ticks.append((label, t))
    return ticks


def week_grid(
    cells: dict[tuple[int, int], tuple[float, int]],
    *,
    good: float,
    min_runs: int = 3,
    caption: str = "",
) -> str:
    """7 rows (Monday to Sunday) by 24 hours. ``cells[(weekday, hour)] = (score, runs)`` with the
    score from 0 (bad) to 1 (good); ``good`` is unused here and kept for the legend."""
    del good
    size, gap, left, top = 14, 8, 44, 26
    width = left + 24 * (size + gap)
    height = top + 7 * (size + gap) + 8
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
        f'aria-label="{escape(caption)}" class="week">'
    ]
    for hour in range(0, 24, 3):
        x = left + hour * (size + gap) + size / 2
        parts.append(
            f'<text x="{x:.1f}" y="14" text-anchor="middle" class="tick light">{hour}h</text>'
        )
    for day in range(7):
        y = top + day * (size + gap)
        parts.append(
            f'<text x="0" y="{y + size - 3}" class="tick light">{tr(WEEKDAYS[day])}</text>'
        )
        for hour in range(24):
            x = left + hour * (size + gap)
            cx, cy = x + size / 2, y + size / 2
            cell = cells.get((day, hour))
            if cell is None:
                parts.append(
                    f'<circle cx="{cx}" cy="{cy}" r="1.6" fill="#C9CFDB" fill-opacity="0.35"/>'
                )
                continue
            score, runs = cell
            opacity = 0.2 + 0.8 * max(0.0, min(1.0, score))
            if runs < min_runs:
                opacity = min(opacity, 0.35)
            label = f"{tr(WEEKDAYS[day])} {hour}h: {textfmt.runs(runs)}"
            parts.append(
                f'<circle cx="{cx}" cy="{cy}" r="{size / 2}" fill="{YELLOW}" '
                f'fill-opacity="{opacity:.2f}"><title>{escape(label)}</title></circle>'
            )
    parts.append("</svg>")
    return "".join(parts)


def level_dots(level: int | None) -> str:
    """Four dots, as many filled as the level (0 Ruim to 3 Ótimo)."""
    if level is None:
        return '<span class="dots none" aria-hidden="true">····</span>'
    filled = level + 1
    color = "#D55E00" if level == 0 else INK
    dots = "".join(
        f'<i style="background:{color}"></i>' if i < filled else "<i></i>" for i in range(4)
    )
    return f'<span class="dots" aria-hidden="true">{dots}</span>'
