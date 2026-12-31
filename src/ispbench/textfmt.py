"""Numbers and times as people read them: "486,2 Mbps", "31 ms", "17/12 às 22:14" in Portuguese,
"486.2 Mbps" and "17 Dec, 22:14" in English (follows ``ispbench.i18n``).

Shared by the command line, the reports and the app. An absent value is a dash, never 0.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from ispbench.i18n import language, tr, trn

DASH = "—"


def number(value: float | None, digits: int = 1) -> str:
    if value is None:
        return DASH
    text = f"{value:,.{digits}f}"
    if language() == "en":
        return text
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def elapsed(seconds: float, step: float = 1.0) -> str:
    """Time since a run started, for chart axes: "0,5 s", "45 s", "2 min", "2 min 30 s".

    ``step`` is the distance between labels: below a second, labels need a decimal."""
    if step < 1:
        return f"{number(seconds, 1)} s"
    whole = round(seconds)
    if whole < 60:
        return f"{whole} s"
    minutes, rest = divmod(whole, 60)
    return f"{minutes} min" if rest == 0 else f"{minutes} min {rest} s"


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


def money(value: float | None, symbol: str = "", digits: int = 2) -> str:
    """``R$ 99,90``. ``symbol``: what the person writes before a price; empty for the usual one of
    the language."""
    if value is None:
        return DASH
    symbol = symbol or ("$" if language() == "en" else "R$")
    space = "" if len(symbol) == 1 else "\N{NO-BREAK SPACE}"
    sign = "\N{MINUS SIGN}" if value < 0 else ""
    return f"{sign}{symbol}{space}{number(abs(value), digits)}"


def file_size(size: float) -> str:
    """``640 KB``, ``1,1 MB``: of a file, from its bytes."""
    if size < 1_000_000:
        return f"{number(max(1, size / 1000), 0)} KB"
    if size < 1_000_000_000:
        return f"{number(size / 1_000_000, 1 if size < 100_000_000 else 0)} MB"
    return f"{number(size / 1_000_000_000, 1)} GB"


def megabytes(value: float | None) -> str:
    """``850 MB``, ``2,4 GB``: decimal units, the ones ISPs count data plans in."""
    if value is None:
        return DASH
    if value < 1000:
        return f"{number(value, 0)} MB"
    return f"{number(value / 1000, 1 if value < 100_000 else 0)} GB"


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


def span(value: float) -> str:
    """How long something has been going on, by its largest unit: ``3 dias``, ``5 horas``."""
    if value >= 86_400:
        days = int(value // 86_400)
        return trn("{n} dia", "{n} dias", days).format(n=days)
    if value >= 3600:
        hours = int(value // 3600)
        return trn("{n} hora", "{n} horas", hours).format(n=hours)
    return f"{max(1, int(value // 60))} min"


def when(moment: datetime, *, year: bool = False) -> str:
    pattern = tr("%d/%m/%Y às %H:%M") if year else tr("%d/%m às %H:%M")
    return _strftime(moment, pattern)


def date_text(moment: date) -> str:
    """``17/12/2026`` or ``17 Dec 2026``."""
    return _strftime(moment, tr("%d/%m/%Y"))


def day(moment: date) -> str:
    """``17/12`` or ``17 Dec``."""
    return _strftime(moment, tr("%d/%m"))


def clock(moment: datetime) -> str:
    return moment.strftime("%H:%M")


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _strftime(moment: date, pattern: str) -> str:
    # %b follows the C library's locale; the month names are written here instead, so the text
    # does not depend on how the system is set up.
    return moment.strftime(pattern.replace("%b", _MONTHS[moment.month - 1]))


def ago(moment: datetime, now: datetime | None = None) -> str:
    """``agora``, ``há 5 min``, ``há 2 horas``, ``ontem às 22:14``, or the date."""
    reference = now or datetime.now(UTC).astimezone(moment.tzinfo)
    seconds_ago = (reference - moment).total_seconds()
    if seconds_ago < 60:
        return tr("agora")
    if seconds_ago < 3600:
        return tr("há {n} min").format(n=int(seconds_ago // 60))
    if seconds_ago < 6 * 3600 and reference.date() == moment.date():
        hours = int(seconds_ago // 3600)
        return trn("há {n} hora", "há {n} horas", hours).format(n=hours)
    if reference.date() == moment.date():
        return tr("hoje às {time}").format(time=clock(moment))
    if (reference.date() - moment.date()).days == 1:
        return tr("ontem às {time}").format(time=clock(moment))
    return when(moment, year=moment.year != reference.year)


def soon(moment: datetime, now: datetime | None = None) -> str:
    """``hoje às 21:30``, ``amanhã às 04:00``, or the date."""
    reference = now or datetime.now(UTC).astimezone(moment.tzinfo)
    days = (moment.date() - reference.date()).days
    if days == 0:
        return tr("hoje às {time}").format(time=clock(moment))
    if days == 1:
        return tr("amanhã às {time}").format(time=clock(moment))
    return when(moment, year=moment.year != reference.year)


def link(value: float | None) -> str:
    """The speed a port agrees on, as it is printed on the box: ``1 Gbps``, ``100 Mbps``."""
    if value is None:
        return DASH
    if value >= 1000:
        gigabits = value / 1000
        return f"{number(gigabits, 0 if gigabits == int(gigabits) else 1)} Gbps"
    return f"{number(value, 0)} Mbps"


SCORE = "0-100"
"""The unit of a score: the number alone, without decimals."""


def unit(value: float | None, unit_name: str) -> str:
    """Format by unit name: ``Mbps``, ``ms``, ``%`` or ``s``."""
    match unit_name:
        case "0-100":
            return DASH if value is None else number(value, 0)
        case "Mbps":
            return mbps(value)
        case "ms":
            return ms(value)
        case "%":
            return pct(value)
        case "s":
            return seconds(value)
        case "MB/s":
            return DASH if value is None else f"{number(value, 0 if value >= 100 else 1)} MB/s"
        case "dBm":
            return DASH if value is None else f"{number(value, 0)} dBm"
    return number(value)


def sentence(text: str) -> str:
    """With a capital letter and a period, for a phrase that also goes in the middle of others."""
    return f"{text[:1].upper()}{text[1:]}."


def short_id(value: str) -> str:
    """The last 8 characters of a UUIDv7: the random part, so short ids rarely collide."""
    return value.replace("-", "")[-8:]


def runs(count: int) -> str:
    """``1 medição``, ``312 medições``."""
    return trn("{n} medição", "{n} medições", count).format(n=number(count, 0))


def runs_and_days(runs: int, days: int) -> str:
    """``48 medições em 6 dias``: a conclusion rests on the days, so both are always said."""
    return tr("{runs} em {days}").format(
        runs=trn("{n} medição", "{n} medições", runs).format(n=runs),
        days=trn("{n} dia", "{n} dias", days).format(n=days),
    )
