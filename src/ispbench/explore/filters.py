"""Which runs to look at (docs/plano/12, 12.4).

Several values of one filter add up ("sala ou quarto"); different filters cross ("quarto e
5 GHz"); any of them can be turned around ("todos menos o quarto"). A filter is a small piece of
text, so it can be saved, sent to another computer and typed in the command line.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from ispbench import textfmt
from ispbench.domain.clock import parse_utc
from ispbench.i18n import N_, tr, trn

if TYPE_CHECKING:
    from ispbench.explore.table import Table

WHEN = "when"
TEXT = "text"
METRIC = "metric:"
"""``metric:download_mbps``: between two numbers."""
UNKNOWN = "?"
"""The runs that do not know a field."""


@dataclass(frozen=True, slots=True)
class Filter:
    field: str
    """One of ``explore.fields``, ``when``, ``text`` or ``metric:…``."""
    values: tuple[str, ...] = ()
    low: float | None = None
    high: float | None = None
    exclude: bool = False

    def to_dict(self) -> dict[str, Any]:
        found: dict[str, Any] = {"field": self.field}
        if self.values:
            found["values"] = list(self.values)
        for name in ("low", "high"):
            if getattr(self, name) is not None:
                found[name] = getattr(self, name)
        if self.exclude:
            found["exclude"] = True
        return found

    @classmethod
    def from_dict(cls, data: Any) -> Filter:
        """Raises ``ValueError`` for what is not a filter this app knows."""
        from ispbench.explore import fields, metrics

        if not isinstance(data, dict) or not isinstance(data.get("field"), str):
            raise ValueError(tr("Não é um filtro."))
        name = data["field"]
        if name.startswith(METRIC):
            if not metrics.known(name.removeprefix(METRIC)):
                raise ValueError(tr("Filtro desconhecido: {name}").format(name=name))
        elif name not in (WHEN, TEXT) and not fields.known(name):
            raise ValueError(tr("Filtro desconhecido: {name}").format(name=name))
        values = data.get("values", ())
        if not isinstance(values, list | tuple) or not all(isinstance(v, str) for v in values):
            raise ValueError(tr("Não é um filtro."))
        limits = [data.get(k) for k in ("low", "high")]
        if any(v is not None and not isinstance(v, int | float) for v in limits):
            raise ValueError(tr("Não é um filtro."))
        low, high = (None if v is None else float(v) for v in limits)
        made = cls(name, tuple(values), low, high, bool(data.get("exclude", False)))
        if name == WHEN and values:
            span_of(made.values[0], (), datetime.now().astimezone())  # raises when it is no date
        return made

    @property
    def turned(self) -> Filter:
        return replace(self, exclude=not self.exclude)


def plain(text: str) -> str:
    """Without accents or capitals, so ``agua`` finds ``Água``."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


# --- when -----------------------------------------------------------------------------------------

LAST = (1, 7, 30, 90, 365)
PRESETS = (
    ("last:1", N_("Últimas 24 horas")),
    ("last:7", N_("Últimos 7 dias")),
    ("last:30", N_("Últimos 30 dias")),
    ("last:90", N_("Últimos 90 dias")),
    ("last:365", N_("Último ano")),
    ("month:0", N_("Este mês")),
    ("month:1", N_("Mês passado")),
)
_BETWEEN = re.compile(r"between:(\d{4}-\d\d-\d\d)?:(\d{4}-\d\d-\d\d)?")

Span = tuple[float, float]
"""From, inclusive, to, exclusive, in seconds since 1970."""
ALWAYS: Span = (float("-inf"), float("inf"))


def between(first: date | None, last: date | None) -> Filter:
    """From the start of ``first`` to the end of ``last``."""
    start, end = (d.isoformat() if d else "" for d in (first, last))
    return Filter(WHEN, (f"between:{start}:{end}",))


def _midnight(day: date, now: datetime) -> float:
    return datetime(day.year, day.month, day.day, tzinfo=now.tzinfo).timestamp()


def span_of(value: str, events: Iterable[tuple[str, float]], now: datetime) -> Span:
    kind, _, rest = value.partition(":")
    if kind == "last" and rest.isdigit() and int(rest) > 0:
        return (now - timedelta(days=int(rest))).timestamp(), float("inf")
    if kind == "month" and rest.isdigit():
        month = now.year * 12 + now.month - 1 - int(rest)
        first = date(month // 12, month % 12 + 1, 1)
        after = date((month + 1) // 12, (month + 1) % 12 + 1, 1)
        return _midnight(first, now), _midnight(after, now)
    if kind == "between" and (found := _BETWEEN.fullmatch(value)):
        start, end = (date.fromisoformat(d) if d else None for d in found.groups())
        return (
            _midnight(start, now) if start else ALWAYS[0],
            _midnight(end + timedelta(days=1), now) if end else ALWAYS[1],
        )
    if kind == "event":
        event, _, side = rest.partition(":")
        at = dict(events).get(event)
        if side in ("before", "after"):
            if at is None:
                return ALWAYS  # it was deleted: it no longer splits anything
            return (ALWAYS[0], at) if side == "before" else (at, ALWAYS[1])
    raise ValueError(tr("Período desconhecido: {text}").format(text=value))


# --- which runs pass ------------------------------------------------------------------------------


def _by_time(table: Table, wanted: Filter) -> list[bool]:
    events = [(e.id, parse_utc(e.at).timestamp()) for e in table.around.events]
    now = datetime.now().astimezone()
    spans = [span_of(v, events, now) for v in wanted.values] or [ALWAYS]
    if len(spans) == 1:
        start, end = spans[0]
        return [start <= t < end for t in table.stamps]
    return [any(start <= t < end for start, end in spans) for t in table.stamps]


def _by_text(table: Table, wanted: Filter) -> list[bool]:
    words = [w for text in wanted.values for w in plain(text).split()]
    texts = table.column("words")
    return [all(w in str(text) for w in words) for text in texts]


def _by_number(table: Table, wanted: Filter) -> list[bool]:
    low = float("-inf") if wanted.low is None else wanted.low
    high = float("inf") if wanted.high is None else wanted.high
    column = table.numbers(wanted.field.removeprefix(METRIC))
    return [v is not None and low <= v <= high for v in column]


def passes(table: Table, wanted: Filter) -> list[bool]:
    """Whether each run passes one filter."""
    from ispbench.explore import fields

    if wanted.field == WHEN:
        found = _by_time(table, wanted)
    elif wanted.field == TEXT:
        found = _by_text(table, wanted)
    elif wanted.field.startswith(METRIC):
        found = _by_number(table, wanted)
    elif not wanted.values:
        return [True] * table.size
    else:
        values = set(wanted.values)
        nothing = UNKNOWN in values
        column: Sequence[Any] = table.column(wanted.field)
        if fields.named(wanted.field).several:
            found = [not values.isdisjoint(keys) if keys else nothing for keys in column]
        else:
            found = [key in values if key is not None else nothing for key in column]
    return [not ok for ok in found] if wanted.exclude else found


# --- in words -------------------------------------------------------------------------------------


def _day(text: str | None) -> str:
    return date.fromisoformat(text).strftime("%d/%m/%Y") if text else ""


def when_name(value: str, table: Table | None = None) -> str:
    known = dict(PRESETS).get(value)
    if known:
        return tr(known)
    kind, _, rest = value.partition(":")
    if kind == "last":
        return trn("Último dia", "Últimos {n} dias", int(rest)).format(n=rest)
    if kind == "month":
        return trn("Há {n} mês", "Há {n} meses", int(rest)).format(n=rest)
    if kind == "between" and (found := _BETWEEN.fullmatch(value)):
        start, end = map(_day, found.groups())
        if start and end:
            return start if start == end else tr("{a} a {b}").format(a=start, b=end)
        if start:
            return tr("Desde {day}").format(day=start)
        return tr("Até {day}").format(day=end) if end else tr("Qualquer data")
    if kind == "event":
        event, _, side = rest.partition(":")
        found_event = next(
            (e for e in (table.around.events if table else ()) if e.id == event), None
        )
        title = found_event.title if found_event else tr("um evento apagado")
        text = tr("Antes de: {event}") if side == "before" else tr("Depois de: {event}")
        return text.format(event=title)
    return value


def hours_text(hours: Iterable[int]) -> str:
    """``19h às 23h``, ``0h às 6h, 22h às 24h``."""
    wanted = sorted(set(hours))
    groups: list[list[int]] = []
    for hour in wanted:
        if groups and groups[-1][-1] == hour - 1:
            groups[-1].append(hour)
        else:
            groups.append([hour])
    if len(groups) > 1 and groups[0][0] == 0 and groups[-1][-1] == 23:
        groups[0] = groups.pop() + groups[0]  # through midnight
    return ", ".join(tr("{a}h às {b}h").format(a=g[0], b=(g[-1] + 1) % 24 or 24) for g in groups)


def _number_text(wanted: Filter) -> str:
    from ispbench.explore import metrics

    metric = metrics.named(wanted.field.removeprefix(METRIC))
    low, high = (
        None if v is None else textfmt.unit(v, metric.unit) for v in (wanted.low, wanted.high)
    )
    if low and high:
        return tr("{metric} de {a} a {b}").format(metric=metric.title, a=low, b=high)
    if low:
        return tr("{metric} a partir de {a}").format(metric=metric.title, a=low)
    return tr("{metric} até {b}").format(metric=metric.title, b=high or "")


def describe(wanted: Filter, table: Table | None = None) -> str:
    """A filter as people read it: ``Quarto ou Sala``, ``Todos menos: Quarto``."""
    from ispbench.explore import fields

    if wanted.field == WHEN:
        text = tr(" ou ").join(when_name(v, table) for v in wanted.values)
    elif wanted.field == TEXT:
        text = tr("Texto: {text}").format(text=" ".join(wanted.values))
    elif wanted.field.startswith(METRIC):
        text = _number_text(wanted)
    elif wanted.field == "hour":
        text = hours_text(int(v) for v in wanted.values if v.isdigit())
    else:
        found = fields.named(wanted.field)
        names = table.names(wanted.field) if table is not None else {}
        shown = [
            tr("sem registro") if v == UNKNOWN else names.get(v) or found.name_of(v)
            for v in wanted.values
        ]
        text = tr(" ou ").join(shown)
        if found.spelled:
            text = tr("{field}: {value}").format(field=found.title, value=text)
    return tr("Menos: {what}").format(what=text) if wanted.exclude else text


# --- typed ----------------------------------------------------------------------------------------

_TYPED = re.compile(r"\s*([\w:.-][\w:. -]*?)\s*(!=|>=|<=|=)\s*(.+?)\s*")


def parse(text: str, table: Table) -> Filter:
    """A filter typed in the command line: ``cômodo=Quarto,Sala``, ``download>=100``,
    ``período=last:30``, ``cômodo!=Quarto``. Raises ``ValueError`` in words."""
    from ispbench.explore import fields, metrics

    found = _TYPED.fullmatch(text)
    if found is None:
        raise ValueError(
            tr("“{text}” não é um filtro. Exemplos: cômodo=Quarto, download>=100").format(text=text)
        )
    name, sign, value = found.groups()
    word = plain(name)
    if sign in (">=", "<="):
        metric = metrics.find(name)
        if metric is None:
            raise ValueError(tr("Não conheço a métrica “{name}”.").format(name=name))
        try:
            limit = float(value.replace(",", "."))
        except ValueError:
            raise ValueError(tr("“{value}” não é um número.").format(value=value)) from None
        low, high = (limit, None) if sign == ">=" else (None, limit)
        return Filter(METRIC + metric.key, (), low, high)
    exclude = sign == "!="
    if word in (WHEN, "periodo", "quando"):
        span_of(value, (), datetime.now().astimezone())
        return Filter(WHEN, (value,), exclude=exclude)
    if word in (TEXT, "texto"):
        return Filter(TEXT, (value,), exclude=exclude)
    chosen = fields.find(name)
    if chosen is None:
        raise ValueError(tr("Não conheço o filtro “{name}”.").format(name=name))
    names = {**{k: k for k in table.names(chosen.key)}, **table.names(chosen.key)}
    keys: list[str] = []
    for part in value.split(","):
        asked = plain(part.strip())
        if asked in ("?", "sem registro"):
            keys.append(UNKNOWN)
            continue
        exact = [k for k, n in names.items() if asked in (plain(k), plain(n))]
        close = exact or [k for k, n in names.items() if plain(n).startswith(asked)]
        if not close:
            raise ValueError(
                tr("Nenhuma medição tem “{value}” em {field}. Há: {names}").format(
                    value=part.strip(),
                    field=chosen.title.lower(),
                    names=", ".join(names.values()) or tr("nada"),
                )
            )
        keys += close
    return Filter(chosen.key, tuple(dict.fromkeys(keys)), exclude=exclude)


Describe = Callable[[Filter], str]

__all__ = [
    "METRIC",
    "PRESETS",
    "TEXT",
    "UNKNOWN",
    "WHEN",
    "Filter",
    "between",
    "describe",
    "hours_text",
    "parse",
    "passes",
    "plain",
    "span_of",
    "when_name",
]
