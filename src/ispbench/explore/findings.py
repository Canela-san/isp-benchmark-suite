"""What each chart shows, in a sentence."""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from math import hypot, sqrt
from statistics import median

from ispbench import textfmt
from ispbench.analysis.compare import MIN_DAYS, lowered
from ispbench.analysis.stability import word
from ispbench.analysis.verdicts import builtin_thresholds
from ispbench.explore import data, fields, metrics
from ispbench.explore.board import (
    Chart,
    View,
)
from ispbench.i18n import tr, trn

FEW = 3
LEAST_GROUPS = 4
"""Fewer rooms, or fewer ISPs, than this in the same order happens by chance."""
SURE = 1.3
"""How much wider the margin of a difference is when four numbers are compared at once."""
"""Under this many runs, a point of a line or a square is drawn faded."""
MOST_NAMED = 3
"""With more sides than this, a sentence that names each one is longer than the chart."""


def use_limit(use: str, metric: str) -> list[tuple[float, str]]:
    """Up to where a metric is good for some use, from the same limits as the verdicts."""
    alike = {"download_p10_mbps": "download_mbps", "upload_p10_mbps": "upload_mbps",
             "upload_p50_mbps": "upload_mbps"}  # fmt: skip
    rules = builtin_thresholds()
    return [
        (c.good, tr("bom para {use}").format(use=tr(rule.label).lower()))
        for rule in (*rules.uses, *rules.games, *rules.calls)
        if rule.id == use
        for c in rule.criteria
        if alike.get(c.metric, c.metric) == metric
    ]


def use_lines(metric: str) -> list[tuple[str, str]]:
    """The uses that have a limit for this metric: ``("use:games", "bom para jogos")``."""
    rules = builtin_thresholds()
    found = {}
    for rule in (*rules.uses, *rules.games, *rules.calls):
        for _, text in use_limit(rule.id, metric):
            found[f"use:{rule.id}"] = text
    return list(found.items())


def _worst_hours(curves: data.Curves, higher: bool) -> str:
    if len(curves.curves) > MOST_NAMED:
        return ""
    texts = []
    for curve in curves.curves:
        known = [(y, x) for (x, y), n in zip(curve.line, curve.counts, strict=True) if n >= FEW]
        if len(known) < 4:
            continue
        worst, best = (min(known), max(known)) if higher else (max(known), min(known))
        if best[0] and abs(worst[0] - best[0]) / max(abs(best[0]), 1e-9) < 0.1:
            text = tr("quase igual o dia todo")
        else:
            text = tr("pior às {hour}h ({value})").format(
                hour=f"{worst[1]:.0f}", value=textfmt.unit(worst[0], curves.unit)
            )
        texts.append(f"{curve.name}: {text}" if len(curves.curves) > 1 else textfmt.sentence(text))
    return "; ".join(texts)


def _nine_of_ten(curves: data.Curves, higher: bool) -> str:
    if len(curves.curves) > MOST_NAMED:
        return ""
    texts = []
    for curve in curves.curves:
        if not curve.line:
            continue
        inside = [x for x, share in curve.line if share >= 90]
        limit = max(inside) if higher and inside else None
        if not higher:
            limit = min(inside) if inside else None
        if limit is not None:
            texts.append((curve.name, textfmt.unit(limit, curves.unit)))
    if not texts:
        return ""
    text = (
        tr("Em 90% das medições, pelo menos {values}.")
        if higher
        else tr("Em 90% das medições, no máximo {values}.")
    )
    if len(texts) == 1:
        return text.format(values=texts[0][1])
    each = [tr("{value} em {name}").format(value=v, name=n) for n, v in texts]
    return text.format(values="; ".join(each))


def _hours_to_avoid(parts: Sequence[data.Part], higher: bool) -> str:
    if len(parts) > MOST_NAMED:
        return ""
    texts = []
    for part in parts:
        heat = part.data
        if not isinstance(heat, data.Heat) or len(heat.cells) < 6:
            continue
        pick = min if higher else max
        (day, hour), (value, _) = pick(heat.cells.items(), key=lambda pair: pair[1][0])
        text = tr("pior momento, {day} às {hour}h ({value})").format(
            day=tr(fields.WEEKDAYS[day]).lower(), hour=hour, value=textfmt.unit(value, heat.unit)
        )
        texts.append(f"{part.name}: {text}" if part.name else textfmt.sentence(text))
    return "; ".join(texts)


def _longest_leg(legs: data.Legs) -> str:
    texts = []
    for name, _, found, _ in legs.sides[:MOST_NAMED]:
        leg, value = max(found, key=lambda pair: pair[1])
        total = sum(v for _, v in found)
        if total > 0:
            texts.append(
                tr("{name}: {pct} do tempo é {leg}").format(
                    name=name,
                    pct=textfmt.pct(100 * value / total, 0),
                    leg=tr(data.LEGS[leg]).lower(),
                )
            )
    return "; ".join(texts)


def _steadiest(found: data.Steady) -> str:
    """Who can be counted on, and what spoils the one that cannot."""
    groups = found.groups
    names = {g.name: word(g.score) for g in groups}

    def spoiled(group: data.Steady.Group) -> str:
        known = [
            (cell.score, title, cell.text)
            for (title, _), cell in zip(found.items, group.cells, strict=True)
            if cell is not None and cell.score is not None and cell.counted
        ]
        score, title, text = min(known, default=(100.0, "", ""))
        return tr("{what}: {value}").format(what=lowered(title), value=text) if score < 75 else ""

    if len(groups) == 1:
        group = groups[0]
        text = tr("{word}: nota {score} de 100").format(
            word=names[group.name], score=textfmt.unit(group.score, textfmt.SCORE)
        )
        return f"{text} ({why})." if (why := spoiled(group)) else f"{text}."
    best = max(groups, key=lambda g: g.score)
    worst = min(groups, key=lambda g: g.score)
    if best.score - worst.score < 5:
        return tr("Todos são parecidos: {word}.").format(word=lowered(names[best.name]))
    margins = [(g.high - g.low) / 2 for g in (best, worst)
               if g.high is not None and g.low is not None]  # fmt: skip
    few = min(best.days, worst.days) < MIN_DAYS
    if not few and best.score - worst.score < SURE * hypot(*margins):
        return tr("{name} tem a maior nota, mas a diferença cabe na margem de erro.").format(
            name=best.name
        )
    text = tr("{name} é o mais estável").format(name=best.name)
    why = spoiled(worst)
    text = (
        tr("{text}; {name} é o que mais varia.").format(text=text, name=worst.name)
        if worst.score >= 75 or not why
        else tr("{text}; {name} é o que mais varia ({why}).").format(
            text=text, name=worst.name, why=why
        )
    )
    return f"{text} {tr('São poucos dias: ainda pode mudar.')}" if few else text


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for place in range(start, end + 1):
            ranks[order[place]] = (start + end) / 2
        start = end + 1
    return ranks


def moves_together(pairs: Sequence[tuple[float, float]], least: int = 10) -> float | None:
    """Spearman's correlation: whether one goes up when the other does, in a straight line or not.
    ``None`` with too few pairs, or when one of them never changes."""
    if len(pairs) < least:
        return None
    a, b = _ranks([x for x, _ in pairs]), _ranks([y for _, y in pairs])
    try:
        return statistics.correlation(a, b)
    except statistics.StatisticsError:
        return None


def _together(cloud: data.Cloud) -> str:
    """Side by side, never pooled: two groups apart would look like a relation."""
    found = [
        (r, len(dots))
        for _, _, dots in cloud.groups
        if (r := moves_together([(x, y) for x, y, _ in dots])) is not None
    ]
    x, y = cloud.name_x, lowered(cloud.name_y)
    n = sum(count for _, count in found)
    r = sum(v * count for v, count in found) / n if n else 0.0
    if abs(r) < max(0.3, 2 / sqrt(n) if n else 1.0):
        # In one room the signal hardly changes; from one room to the next, it does.
        among = moves_together(
            [(median(a for a, _, _ in dots), median(b for _, b, _ in dots))
             for _, _, dots in cloud.groups if dots], LEAST_GROUPS,
        )  # fmt: skip
        if among is not None and among >= 0.8:
            return tr("{x} e {y} sobem juntos de uma linha para a outra.").format(x=x, y=y)
        if among is not None and among <= -0.8:
            return tr("De uma linha para a outra, {y} cai quando {x} sobe.").format(
                x=lowered(x), y=y
            )
        return tr("{x} e {y} não parecem andar juntos.").format(x=x, y=y) if n else ""
    if r > 0:
        text = (
            tr("{x} e {y} costumam subir juntos.")
            if r >= 0.6
            else tr("{x} e {y} às vezes sobem juntos.")
        )
    else:
        text = (
            tr("Quando {x} sobe, {y} costuma cair.")
            if r <= -0.6
            else tr("Quando {x} sobe, {y} às vezes cai.")
        )
        x = lowered(x)
    return text.format(x=x, y=y) + " " + tr("Andar junto não quer dizer que um causa o outro.")


def finding(view: View, parts: Sequence[data.Part]) -> str:
    first = parts[0].data
    if len(parts) > 1 and view.chart not in (Chart.WEEK, Chart.WEEK_DIFFERENCE):
        return ""
    higher = metrics.named(view.metric).higher_is_better
    if isinstance(first, data.Curves) and first.axis == "hour":
        return _worst_hours(first, higher)
    if isinstance(first, data.Curves) and first.axis == "value":
        return _nine_of_ten(first, higher)
    if isinstance(first, data.Forest) and first.asked > 1:
        return trn(
            "A margem já conta que {n} pergunta foi feita.",
            "A margem é maior porque são {n} perguntas ao mesmo tempo: alguma daria diferente "
            "só por sorte.",
            first.asked,
        ).format(n=first.asked)
    if isinstance(first, data.Cloud):
        return _together(first)
    if isinstance(first, data.Falls):
        return "; ".join(
            tr("{name}: {n}").format(
                name=s.name,
                n=trn("{n} queda", "{n} quedas", len(s.falls)).format(n=len(s.falls)),
            )
            for s in first.strips
        )
    if isinstance(first, data.Heat) and first.kind == "week" and not first.diverging:
        return _hours_to_avoid(parts, higher)
    if isinstance(first, data.Legs):
        return _longest_leg(first)
    if isinstance(first, data.Steady):
        return _steadiest(first)
    return ""


__all__ = ["FEW", "finding", "moves_together", "use_limit", "use_lines"]
