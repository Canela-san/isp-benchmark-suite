"""An answer as data: what is on the screen as tables a spreadsheet opens, and as JSON for programs.
The app and the command line write the same (docs/plano/12, 12.14)."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from typing import Any

from ispbench import __version__
from ispbench.analysis.compare import DEFAULT_METRICS, Comparison, sample
from ispbench.exchange.tables import CsvStyle, cell
from ispbench.explore import metrics
from ispbench.explore.answer import Answer
from ispbench.explore.maker import ChartAnswer
from ispbench.i18n import language, tr

UNITS = ("Mbps", "MB/s", "ms", "dBm", "%", "R$")
_NUMBER = re.compile(
    r"([+\-\N{MINUS SIGN}]?)([\d.,]+)\s*(" + "|".join(map(re.escape, UNITS)) + r")?"
)
FORMAT = 1


def usual_style() -> CsvStyle:
    return CsvStyle.INTERNATIONAL if language() == "en" else CsvStyle.EXCEL_BR


def _numbers(cells: Sequence[str]) -> tuple[list[float | None], str] | None:
    """The numbers of a column and their unit, when that is all it has."""
    found: list[float | None] = []
    units = set()
    comma = language() != "en"
    for text in cells:
        if text in ("—", ""):
            found.append(None)
            continue
        read = _NUMBER.fullmatch(text)
        if read is None:
            return None
        sign, digits, unit = read.groups()
        digits = digits.replace(".", "").replace(",", ".") if comma else digits.replace(",", "")
        try:
            value = float(digits)
        except ValueError:
            return None
        found.append(value if sign in ("", "+") else -value)
        units.add(unit or "")
    return (found, units.pop()) if len(units) == 1 else None


def _csv(head: Sequence[str], body: Sequence[Sequence[Any]], style: CsvStyle) -> str:
    out = io.StringIO()
    delimiter = ";" if style is CsvStyle.EXCEL_BR else ","
    writer = csv.writer(out, delimiter=delimiter, lineterminator="\r\n")
    writer.writerow(head)
    writer.writerows([[cell(c, style) for c in line] for line in body])
    return out.getvalue()


def chart_csv(chart: ChartAnswer, style: CsvStyle | None = None) -> str:
    """The table of a chart, with numbers as numbers and the unit in the heading."""
    head, body = chart.rows()
    columns: list[Sequence[Any]] = []
    names = []
    for place, name in enumerate(head):
        cells = [line[place] for line in body]
        read = _numbers(cells) if cells else None
        columns.append(read[0] if read else cells)
        names.append(f"{name} ({read[1]})" if read and read[1] else name)
    return _csv(names, list(zip(*columns, strict=True)), style or usual_style())


def charts_csv(answer: Answer, style: CsvStyle | None = None) -> str:
    """Every chart of the panel, one table below the other with its title above."""
    parts = []
    for chart in answer.charts:
        if chart.parts:
            title = _csv([chart.title], [], style or usual_style())
            parts.append(title + chart_csv(chart, style))
    return "\r\n".join(parts)


def runs_table(answer: Answer) -> tuple[list[str], list[list[Any]]]:
    """Each run on the screen, with its side and everything that was measured in it."""
    table = answer.table
    rows = [i for s in answer.sides for i in s.rows]
    known = [
        m
        for m in metrics.CATALOG.values()
        if any(table.numbers(m.key)[i] is not None for i in rows)
    ]
    head = [tr("Lado"), tr("Medida em"), tr("Cenário"), tr("Conexão"), tr("Cômodo")]
    head += [f"{m.title} ({m.unit})" if m.unit else m.title for m in known]
    names = table.names("connection")
    links = table.column("connection")
    body = []
    for side in answer.sides:
        for i in side.rows:
            scenario = table.scenario(i)
            line = [side.name, table.times[i].strftime("%Y-%m-%d %H:%M:%S"),
                    scenario.title if scenario else "", names.get(str(links[i]), ""),
                    table.items[i].run.room]  # fmt: skip
            body.append([*line, *(table.numbers(m.key)[i] for m in known)])
    return head, body


def runs_csv(answer: Answer, style: CsvStyle | None = None) -> str:
    return _csv(*runs_table(answer), style or usual_style())


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _comparison(found: Comparison, reference: str, other: str) -> dict[str, Any]:
    return {
        "reference": reference,
        "other": other,
        "runs": [found.n_a, found.n_b],
        "days": [found.days_a, found.days_b],
        "metrics": [
            {
                "metric": m.metric,
                "unit": m.unit,
                "reference": _round(m.value_a),
                "other": _round(m.value_b),
                "difference": _round(m.diff),
                "low": _round(m.ci_low),
                "high": _round(m.ci_high),
                "outcome": str(m.outcome),
            }
            for m in found.metrics
        ],
    }


def document(answer: Answer) -> dict[str, Any]:
    """The whole answer for a program: the same numbers as on the screen."""
    wanted = list(dict.fromkeys(
        [*DEFAULT_METRICS, *(c.view.metric for c in answer.charts)]
    ))  # fmt: skip
    sides = []
    for side in answer.sides:
        values = {name: sample(side.points(name), name) for name in wanted}
        sides.append(
            {
                "name": side.name,
                "runs": len(side.rows),
                "days": side.days,
                "values": {k: _round(v.value) for k, v in values.items() if v.days},
            }
        )
    reference = answer.reference
    return {
        "format": FORMAT,
        "ispbench": __version__,
        "panel": answer.board.to_dict(),
        "filters": answer.trail,
        "runs": {"shown": answer.shown, "total": answer.total},
        "headline": answer.headline,
        "detail": answer.detail,
        "notices": [n.text for n in answer.notices],
        "left_out": answer.left_out,
        "sides": sides,
        "comparisons": [
            _comparison(found, reference.name if reference else "", other.name)
            for found, other in zip(answer.comparisons, answer.sides[1:], strict=False)
        ],
        "charts": [
            {
                "chart": str(c.view.chart),
                "title": c.title,
                "finding": c.finding,
                "empty": c.empty,
                "head": c.rows()[0],
                "rows": c.rows()[1],
            }
            for c in answer.charts
        ],
    }


__all__ = ["chart_csv", "charts_csv", "document", "runs_csv", "runs_table", "usual_style"]
