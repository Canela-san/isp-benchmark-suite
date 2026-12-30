"""Explaining a difference (docs/plano/12, 12.9): the conditions of the two sides, one by one, and
which ones changed along with the result. It says "mudou junto", never "causou"."""

from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass

from ispbench import textfmt
from ispbench.explore import fields
from ispbench.explore.sides import Chosen
from ispbench.i18n import N_, tr

LOOKED_AT = (
    "medium", "standard", "band", "channel", "room", "computer", "adapter", "router", "network",
    "period", "daytype", "provider", "profile", "power", "vpn", "plan", "tech", "place", "method",
    "limit",
)  # fmt: skip
APART = 0.25
"""How much of the runs must be in different conditions for it to be worth saying."""
SIGNAL_DB = 5.0
NUMBERS = (
    ("signal_dbm", SIGNAL_DB, N_("Sinal do Wi-Fi")),
    ("wifi_busy_pct", 10.0, N_("Canal ocupado")),
)


@dataclass(frozen=True, slots=True)
class Cause:
    name: str
    a: str
    b: str
    share: float
    """How different the two are: 0 the same, 1 nothing in common."""

    @property
    def sentence(self) -> str:
        return tr("{name}: {a} de um lado, {b} do outro").format(name=self.name, a=self.a, b=self.b)


def _mix(side: Chosen, key: str) -> Counter[str]:
    column = side.table.column(key)
    return Counter(str(k) for i in side.rows if (k := column[i]) is not None)


def _said(counts: Counter[str], names: dict[str, str]) -> str:
    """``quase tudo Sala``, ``Sala 60%, Quarto 40%``."""
    total = sum(counts.values())
    parts = []
    for key, count in counts.most_common(2):
        share = count / total
        name = names.get(key, key)
        if share >= 0.95:
            return name
        parts.append(f"{name} {textfmt.pct(100 * share, 0)}")
    return ", ".join(parts)


def explain(a: Chosen, b: Chosen, split: str = "") -> list[Cause]:
    """What differs between the runs of the two sides, the most different first. ``split`` is what
    is being compared: it differs by definition."""
    found = []
    for key in LOOKED_AT:
        if key == split:
            continue
        of_a, of_b = _mix(a, key), _mix(b, key)
        total_a, total_b = sum(of_a.values()), sum(of_b.values())
        if total_a < 0.5 * len(a.rows) or total_b < 0.5 * len(b.rows):
            continue  # most runs do not say: nothing to tell
        apart = 0.5 * sum(abs(of_a[k] / total_a - of_b[k] / total_b) for k in of_a | of_b)
        if apart >= APART:
            names = a.table.names(key)
            found.append(
                Cause(fields.named(key).title, _said(of_a, names), _said(of_b, names), apart)
            )
    for metric, notice, name in NUMBERS:
        ours, theirs = ([v for _, v in s.values(metric)] for s in (a, b))
        if len(ours) < 3 or len(theirs) < 3:
            continue
        x, y = statistics.median(ours), statistics.median(theirs)
        if abs(x - y) >= notice:
            unit = "dBm" if metric == "signal_dbm" else "%"
            found.append(
                Cause(tr(name), textfmt.unit(x, unit), textfmt.unit(y, unit),
                      min(1.0, abs(x - y) / (4 * notice)))
            )  # fmt: skip
    return sorted(found, key=lambda c: -c.share)


__all__ = ["Cause", "explain"]
