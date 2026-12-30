"""What a run can be filtered, split and gathered by (docs/plano/12, 12.4)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from ispbench import textfmt
from ispbench.analysis.ceiling import PORT, WIFI
from ispbench.analysis.compare import PROVIDER_NAMES
from ispbench.analysis.periods import HOURS, LABELS, Period, period_of
from ispbench.domain import Medium, Run, RunStatus, Trigger
from ispbench.domain import flags as run_flags
from ispbench.environment import SIGNAL_WORDS, Scene, Trait, band_text, signal_word
from ispbench.explore.filters import plain
from ispbench.explore.holidays import is_holiday
from ispbench.i18n import N_, tr
from ispbench.labels import ACCESS_LABELS, MEDIUM_LABELS, PROFILE_LABELS, STANDARD_LABELS
from ispbench.netinfo.wifi import band_of
from ispbench.services import kinds_of

if TYPE_CHECKING:
    from ispbench.explore.table import Table

Read = Callable[["Table"], tuple[Sequence[Any], dict[str, str]]]
"""The key of each run and the name of each key."""


class Group(StrEnum):
    WHEN = "when"
    WHO = "who"
    WHERE = "where"
    LINK = "link"
    WITH = "with"
    HOW = "how"
    QUALITY = "quality"


GROUP_NAMES = {
    Group.WHEN: N_("Quando"),
    Group.WHO: N_("Quem"),
    Group.WHERE: N_("Onde"),
    Group.LINK: N_("Por onde"),
    Group.WITH: N_("Com o quê"),
    Group.HOW: N_("Como"),
    Group.QUALITY: N_("Qualidade"),
}
WEEKDAYS = (
    N_("Segunda"), N_("Terça"), N_("Quarta"), N_("Quinta"), N_("Sexta"), N_("Sábado"),
    N_("Domingo"),
)  # fmt: skip
DAY_TYPES = {"work": N_("Dia útil"), "weekend": N_("Fim de semana"), "holiday": N_("Feriado")}
STATUS_NAMES = {
    RunStatus.OK: N_("Concluída"),
    RunStatus.PARTIAL: N_("Em parte"),
    RunStatus.FAILED: N_("Falhou"),
    RunStatus.CANCELLED: N_("Interrompida"),
}
TRIGGERS = {
    Trigger.MANUAL: N_("Feita à mão"),
    Trigger.SCHEDULED: N_("De uma campanha"),
    Trigger.IMPORTED: N_("Importada"),
}
LIMITS = {PORT: N_("A porta de rede"), WIFI: N_("O Wi-Fi"), "none": N_("Nenhum dos dois")}
POWER = {"plugged": N_("Na tomada"), "battery": N_("Na bateria")}
YES_NO = {"yes": N_("Sim"), "no": N_("Não")}
CLEAN = {"yes": N_("Só medições limpas"), "no": N_("Com alguma observação")}
SPOILING = frozenset(
    {
        run_flags.BACKGROUND_TRAFFIC,
        run_flags.CONTEXT_CHANGED,
        run_flags.VPN,
        run_flags.CPU_BUSY,
        run_flags.PORT_SLOWED,
        run_flags.NO_NETWORK,
        run_flags.MEDIUM_MISMATCH,
        run_flags.BAND_MISMATCH,
    }
)
"""What makes a number say something else than the ISP. An outage is not among them: it is just what
has to be counted."""


@dataclass(frozen=True, slots=True)
class Field:
    key: str
    name: str
    group: Group
    read: Read
    several: bool = False
    """A run may have more than one (tags, notes on its quality)."""
    spelled: bool = False
    """Its values need the name of the field beside them: ``Canal: 36``."""
    fixed: tuple[str, ...] = ()
    """Keys in the only order that makes sense; the others go by name."""
    split: bool = True
    """Whether it makes sides worth comparing."""
    words: dict[str, str] | None = None
    """Names that do not depend on the data."""

    @property
    def title(self) -> str:
        return tr(self.name)

    def name_of(self, key: str) -> str:
        """Without a table: of a filter that came from elsewhere."""
        return tr(self.words[key]) if self.words and key in self.words else key

    def ordered(self, keys: Sequence[Any], names: dict[str, str]) -> dict[str, str]:
        used = {k for key in keys for k in (key if self.several else (key,)) if k is not None}
        if self.fixed:
            order = {key: place for place, key in enumerate(self.fixed)}
            found = sorted(used, key=lambda k: (order.get(k, len(order)), k))
        else:
            found = sorted(used, key=lambda k: _natural(names.get(k) or str(k)))
        return {k: names.get(k) or self.name_of(k) for k in found}


def _natural(text: str) -> tuple[tuple[int, float, str], ...]:
    """``Canal 6`` before ``Canal 36``."""
    parts: list[tuple[int, float, str]] = []
    digits = letters = ""
    for char in plain(text) + "\0":
        if char.isdigit():
            if letters:
                parts.append((1, 0.0, letters))
                letters = ""
            digits += char
        else:
            if digits:
                parts.append((0, float(digits), ""))
                digits = ""
            letters += char
    parts.append((1, 0.0, letters))
    return tuple(parts)


# --- readers --------------------------------------------------------------------------------------


def _of_run(read: Callable[[Run], object], words: dict[Any, str] | None = None) -> Read:
    def column(table: Table) -> tuple[list[str | None], dict[str, str]]:
        keys = [None if (v := read(m.run)) is None else str(v) for m in table.items]
        names = {str(k): tr(v) for k, v in (words or {}).items()}
        return keys, names

    return column


def _hour(table: Table) -> tuple[list[str], dict[str, str]]:
    return [str(t.hour) for t in table.times], {str(h): f"{h}h" for h in range(24)}


def _period(table: Table) -> tuple[list[str], dict[str, str]]:
    names = {str(p): f"{textfmt.sentence(tr(LABELS[p]))[:-1]} ({tr(HOURS[p])})" for p in Period}
    return [str(period_of(t)) for t in table.times], names


def _weekday(table: Table) -> tuple[list[str], dict[str, str]]:
    return [str(d.weekday()) for d in table.days], {str(i): tr(n) for i, n in enumerate(WEEKDAYS)}


def _day_type(table: Table) -> tuple[list[str], dict[str, str]]:
    keys = [
        "holiday"
        if is_holiday(day, m.run.local_tz)
        else "weekend"
        if day.weekday() >= 5
        else "work"
        for day, m in zip(table.days, table.items, strict=True)
    ]
    return keys, {k: tr(v) for k, v in DAY_TYPES.items()}


def _day(table: Table) -> tuple[list[str], dict[str, str]]:
    keys = [d.isoformat() for d in table.days]
    return keys, {d.isoformat(): textfmt.day(d) for d in set(table.days)}


def _week(table: Table) -> tuple[list[str], dict[str, str]]:
    starts = [d - timedelta(days=d.weekday()) for d in table.days]
    names = {
        d.isoformat(): tr("{a} a {b}").format(
            a=textfmt.day(d), b=textfmt.day(d + timedelta(days=6))
        )
        for d in set(starts)
    }
    return [d.isoformat() for d in starts], names


def _month(table: Table) -> tuple[list[str], dict[str, str]]:
    keys = [f"{d.year}-{d.month:02d}" for d in table.days]
    return keys, {f"{d.year}-{d.month:02d}": f"{d.month:02d}/{d.year}" for d in set(table.days)}


def _scenario(table: Table) -> tuple[list[str], dict[str, str]]:
    keys = [m.run.scenario_id for m in table.items]
    return keys, {k: s.title for k, s in table.around.scenarios.items()}


def _kinds(table: Table) -> list[Any]:
    """The connection of each run, among the ones of its scenario."""
    rows: dict[str, list[int]] = {}
    for index, item in enumerate(table.items):
        rows.setdefault(item.run.scenario_id, []).append(index)
    found: list[Any] = [None] * table.size
    for places in rows.values():
        kinds = kinds_of([table.items[i].run for i in places])
        for place, kind in zip(places, kinds, strict=True):
            found[place] = kind
    return found


def _source(table: Table) -> tuple[list[str], dict[str, str]]:
    """Each connection of each scenario: the same sides, with the same keys, as
    ``services.sides``."""
    kinds = _kinds(table)
    of_each: dict[str, set[Any]] = {}
    for item, kind in zip(table.items, kinds, strict=True):
        of_each.setdefault(item.run.scenario_id, set()).add(kind)
    keys, names = [], {}
    for item, kind in zip(table.items, kinds, strict=True):
        scenario = table.around.scenarios.get(item.run.scenario_id)
        title = scenario.title if scenario else item.run.scenario_id
        key, name = item.run.scenario_id, title
        if len(of_each[key]) > 1:
            text = kind.name if kind else tr("Conexão não registrada")
            key, name = f"{key}|{kind.key if kind else ''}", f"{title} · {text}"
        keys.append(key)
        names[key] = name
    return keys, names


def _connection(table: Table) -> tuple[list[str | None], dict[str, str]]:
    kinds = _kinds(table)
    names = {k.key: k.name for k in sorted({k for k in kinds if k}, key=lambda k: k.order)}
    return [k.key if k else None for k in kinds], names


def _of_scenario(read: Callable[[Any], object], words: dict[Any, str] | None = None) -> Read:
    def column(table: Table) -> tuple[list[str | None], dict[str, str]]:
        values = {k: read(s) for k, s in table.around.scenarios.items()}
        known = {k: None if v is None else str(v) for k, v in values.items()}
        names = {str(k): tr(v) for k, v in (words or {}).items()}
        return [known.get(m.run.scenario_id) for m in table.items], names

    return column


def _plan(table: Table) -> tuple[Sequence[Any], dict[str, str]]:
    keys, _ = _of_scenario(lambda s: f"{s.plan_down_mbps:g}" if s.plan_down_mbps else None)(table)
    return keys, {k: f"{textfmt.number(float(k), 0)} Mbps" for k in set(keys) if k}


def _campaign(table: Table) -> tuple[list[str | None], dict[str, str]]:
    return [m.run.campaign_id for m in table.items], {
        k: c.title for k, c in table.around.campaigns.items()
    }


def _trait(trait: Trait) -> Read:
    def column(table: Table) -> tuple[list[str | None], dict[str, str]]:
        scene: Scene = table.around.scene
        names: dict[str, str] = {}
        keys: list[str | None] = []
        for item in table.items:
            known = scene.of(item.run, trait)
            if known is not None:
                names[known[0]] = known[1]
            keys.append(known[0] if known else None)
        return keys, names

    return column


def _signal(table: Table) -> tuple[list[str | None], dict[str, str]]:
    names = {}
    limits = [limit for limit, _ in SIGNAL_WORDS]
    keys: list[str | None] = []
    for item in table.items:
        dbm = item.seen.signal_dbm
        if dbm is None:
            keys.append(None)
            continue
        place = next((i for i, limit in enumerate(limits) if dbm >= limit), len(limits))
        text = signal_word(dbm) or ""
        above = f"{limits[place]:.0f} dBm" if place < len(limits) else ""
        detail = (
            tr("{limit} ou mais").format(limit=above)
            if above
            else tr("menos de {limit}").format(limit=f"{limits[-1]:.0f} dBm")
        )
        keys.append(str(place))
        names[str(place)] = f"{text[:1].upper()}{text[1:]} ({detail})"
    return keys, names


def _flags(table: Table) -> tuple[list[tuple[str, ...]], dict[str, str]]:
    keys = [tuple(f for f in m.run.flags if f != run_flags.LEGACY_IMPORT) for m in table.items]
    used = {f for flags in keys for f in flags}
    return keys, {f: run_flags.describe(f).rstrip(".") for f in used}


def _clean(table: Table) -> tuple[list[str], dict[str, str]]:
    keys = [
        "yes" if m.run.status is RunStatus.OK and SPOILING.isdisjoint(m.run.flags) else "no"
        for m in table.items
    ]
    return keys, {k: tr(v) for k, v in CLEAN.items()}


def _limit(table: Table) -> tuple[list[str | None], dict[str, str]]:
    keys = [
        m.metrics.limited_by or ("none" if m.metrics.ceiling_mbps else None) for m in table.items
    ]
    return keys, {k: tr(v) for k, v in LIMITS.items()}


def _provider(table: Table) -> tuple[Sequence[Any], dict[str, str]]:
    return [m.metrics.speed_provider for m in table.items], dict(PROVIDER_NAMES)


def _power(table: Table) -> tuple[Sequence[Any], dict[str, str]]:
    states = {True: "battery", False: "plugged", None: None}
    return [states[m.seen.on_battery] for m in table.items], {k: tr(v) for k, v in POWER.items()}


def _tags(table: Table) -> tuple[list[tuple[str, ...]], dict[str, str]]:
    return [m.run.tags for m in table.items], {}


def _band(run: Run) -> str | None:
    band = band_of(run.wifi_freq_mhz)
    return None if band is None else f"{band:g}"


def _band_names(table: Table) -> tuple[list[str | None], dict[str, str]]:
    keys = [_band(m.run) for m in table.items]
    return keys, {k: band_text(float(k)) for k in set(keys) if k}


def _port(table: Table) -> tuple[list[str | None], dict[str, str]]:
    keys = [
        f"{m.run.link_mbps:g}" if m.run.iface_kind is Medium.ETHERNET and m.run.link_mbps else None
        for m in table.items
    ]
    return keys, {k: f"{textfmt.number(float(k), 0)} Mbps" for k in set(keys) if k}


def _medium(run: Run) -> Medium | None:
    return None if run.iface_kind is Medium.OTHER else run.iface_kind


def _words(table: Table) -> tuple[list[str], dict[str, str]]:
    """Everything written about a run, to search in."""
    scene, texts = table.around.scene, []
    for item in table.items:
        run = item.run
        scenario = table.around.scenarios.get(run.scenario_id)
        traits = (known[1] for trait in Trait if (known := scene.of(run, trait)))
        parts = (
            scenario.title if scenario else None, run.title, run.notes, run.router_name,
            run.isp_name_seen, *run.tags, *traits,
        )  # fmt: skip
        texts.append(plain(" ".join(p for p in parts if p)))
    return texts, {}


# --- the list -------------------------------------------------------------------------------------

_G = Group
FIELDS = (
    Field("source", N_("Cenário e conexão"), _G.WHO, _source),
    Field("scenario", N_("Cenário"), _G.WHO, _scenario),
    Field("isp", N_("Operadora"), _G.WHO, _of_scenario(lambda s: s.isp_name)),
    Field("plan", N_("Plano contratado"), _G.WHO, _plan, spelled=True),
    Field(
        "tech", N_("Tecnologia"), _G.WHO, _of_scenario(lambda s: s.access_tech, ACCESS_LABELS),
        words={str(k): v for k, v in ACCESS_LABELS.items()},
    ),
    Field("campaign", N_("Campanha"), _G.WHO, _campaign),
    Field("place", N_("Lugar"), _G.WHERE, _of_scenario(lambda s: s.location_label)),
    Field("room", N_("Cômodo"), _G.WHERE, _of_run(lambda r: r.room)),
    Field(
        "medium", N_("Cabo ou Wi-Fi"), _G.LINK, _of_run(_medium, MEDIUM_LABELS),
        fixed=("ethernet", "wifi", "cellular"),
        words={str(k): v for k, v in MEDIUM_LABELS.items()},
    ),
    Field("connection", N_("Conexão"), _G.LINK, _connection),
    Field(
        "standard", N_("Padrão do Wi-Fi"), _G.LINK,
        _of_run(lambda r: r.wifi_standard, STANDARD_LABELS),
        words={str(k): v for k, v in STANDARD_LABELS.items()},
    ),
    Field("band", N_("Banda do Wi-Fi"), _G.LINK, _band_names, fixed=("2.4", "5", "6")),
    Field("channel", N_("Canal do Wi-Fi"), _G.LINK, _of_run(lambda r: r.wifi_channel),
          spelled=True),
    Field("signal", N_("Sinal do Wi-Fi"), _G.LINK, _signal, spelled=True,
          fixed=("0", "1", "2", "3")),
    Field("port", N_("Velocidade da porta"), _G.LINK, _port, spelled=True),
    Field("router", N_("Roteador"), _G.LINK, _of_run(lambda r: r.router_name)),
    Field("network", N_("Rede"), _G.LINK, _trait(Trait.NETWORK)),
    Field("computer", N_("Computador"), _G.WITH, _trait(Trait.COMPUTER)),
    Field("adapter", N_("Placa de rede"), _G.WITH, _trait(Trait.ADAPTER)),
    Field("system", N_("Sistema"), _G.WITH, _of_run(lambda r: r.os)),
    Field("power", N_("Energia"), _G.WITH, _power, words=POWER),
    Field(
        "vpn", N_("Com VPN"), _G.WITH,
        _of_run(lambda r: "yes" if run_flags.VPN in r.flags else "no", YES_NO),
        spelled=True, fixed=("yes", "no"), words=YES_NO,
    ),
    Field("hour", N_("Hora"), _G.WHEN, _hour, fixed=tuple(map(str, range(24))), split=False),
    Field("period", N_("Período do dia"), _G.WHEN, _period, fixed=tuple(map(str, Period))),
    Field("weekday", N_("Dia da semana"), _G.WHEN, _weekday, fixed=tuple(map(str, range(7))),
          words={str(i): n for i, n in enumerate(WEEKDAYS)}),
    Field("daytype", N_("Tipo de dia"), _G.WHEN, _day_type, fixed=tuple(DAY_TYPES),
          words=DAY_TYPES),
    Field("month", N_("Mês"), _G.WHEN, _month, fixed=("",)),
    Field("week", N_("Semana"), _G.WHEN, _week, fixed=("",)),
    Field("day", N_("Dia"), _G.WHEN, _day, fixed=("",), split=False),
    Field("profile", N_("Tipo de teste"), _G.HOW, _of_run(lambda r: r.profile, PROFILE_LABELS),
          words={str(k): v for k, v in PROFILE_LABELS.items()}),
    Field("provider", N_("Teste de velocidade"), _G.HOW, _provider, words=PROVIDER_NAMES),
    Field("trigger", N_("Como começou"), _G.HOW, _of_run(lambda r: r.trigger, TRIGGERS),
          words={str(k): v for k, v in TRIGGERS.items()}),
    Field("method", N_("Versão da metodologia"), _G.HOW, _of_run(lambda r: r.method_version),
          spelled=True),
    Field("clean", N_("Qualidade da medição"), _G.QUALITY, _clean, fixed=("yes", "no"),
          words=CLEAN, split=False),
    Field("flag", N_("Observação"), _G.QUALITY, _flags, several=True, split=False,
          words={k: v.rstrip(".") for k, v in run_flags.DESCRIPTIONS.items()}),
    Field("status", N_("Situação"), _G.QUALITY, _of_run(lambda r: r.status, STATUS_NAMES),
          words={str(k): v for k, v in STATUS_NAMES.items()}, split=False),
    Field("limit", N_("Quem era o limite"), _G.QUALITY, _limit, spelled=True,
          fixed=(WIFI, PORT, "none"), words=LIMITS),
    Field("starred", N_("Favorita"), _G.QUALITY,
          _of_run(lambda r: "yes" if r.starred else "no", YES_NO), spelled=True,
          fixed=("yes", "no"), words=YES_NO, split=False),
    Field("tag", N_("Etiqueta"), _G.QUALITY, _tags, several=True),
    Field("words", "", _G.QUALITY, _words, split=False),
)  # fmt: skip
_BY_KEY = {f.key: f for f in FIELDS}
HIDDEN = frozenset({"words", "source", "day", "week", "month"})
"""Not offered as filters: the first is what the search reads, the others split and gather."""
EVENT = "event:"
"""``event:<id>``: before and after something the person wrote down."""
ALIASES = {
    "cenario": "scenario", "operadora": "isp", "plano": "plan", "tecnologia": "tech",
    "campanha": "campaign", "lugar": "place", "comodo": "room", "meio": "medium",
    "conexao": "connection", "padrao": "standard", "banda": "band", "canal": "channel",
    "sinal": "signal", "porta": "port", "roteador": "router", "rede": "network",
    "computador": "computer", "placa": "adapter", "sistema": "system", "energia": "power",
    "hora": "hour", "semana": "week", "dia": "day", "mes": "month", "perfil": "profile",
    "velocidade": "provider", "metodologia": "method", "limpa": "clean", "marca": "flag",
    "situacao": "status", "limite": "limit", "favorita": "starred", "etiqueta": "tag",
}  # fmt: skip


def _event(event_id: str) -> Field:
    def column(table: Table) -> tuple[list[str | None], dict[str, str]]:
        event = next((e for e in table.around.events if e.id == event_id), None)
        if event is None:
            return [None] * table.size, {}
        mine = event.scenario_id
        keys = [
            None
            if mine not in (None, m.run.scenario_id)
            else "before"
            if m.run.started_at < event.at
            else "after"
            for m in table.items
        ]
        return keys, {"before": tr("Antes"), "after": tr("Depois")}

    words = {"before": N_("Antes"), "after": N_("Depois")}
    return Field(
        EVENT + event_id, N_("Antes e depois"), Group.WHEN, column, fixed=("before", "after"),
        words=words,
    )  # fmt: skip


def named(key: str) -> Field:
    """Raises ``KeyError`` for one that does not exist."""
    return _event(key.removeprefix(EVENT)) if key.startswith(EVENT) else _BY_KEY[key]


def known(key: str) -> bool:
    return key in _BY_KEY or (key.startswith(EVENT) and len(key) > len(EVENT))


def find(text: str) -> Field | None:
    """By its key or by its name, as someone types it."""
    word = plain(text).strip()
    key = ALIASES.get(word, word)
    if key in _BY_KEY and key != "words":
        return _BY_KEY[key]
    return next((f for f in FIELDS if f.name and word in (plain(f.name), plain(f.title))), None)


__all__ = ["EVENT", "FIELDS", "GROUP_NAMES", "HIDDEN", "Field", "Group", "find", "known", "named"]
