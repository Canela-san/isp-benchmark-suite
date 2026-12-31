"""What the app's screens ask of the data, without Qt (docs/plano/05-arquitetura.md, 5.2).

The screens only format what comes from here, so the numbers on a screen are the same ones the
command line and the report show, and they can be tested without a window.
"""

from __future__ import annotations

import contextlib
import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from ispbench import textfmt
from ispbench.analysis.ceiling import PORT
from ispbench.analysis.dns_advice import DnsAdvice, dns_advice
from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.stats import percentile
from ispbench.analysis.verdicts import Level, Verdict, builtin_thresholds, verdicts
from ispbench.config import Config
from ispbench.domain import Medium, Run, RunPrivate, Scenario, WifiStandard
from ispbench.domain import flags as run_flags
from ispbench.domain.clock import format_utc, parse_utc
from ispbench.domain.floorplan import MAX_NAME, Point
from ispbench.environment import (
    Change,
    ConnectionKind,
    Scene,
    band_text,
    changes,
    connection_of,
    scene,
    signal_word,
)
from ispbench.i18n import tr, trn
from ispbench.labels import STANDARD_LABELS
from ispbench.measured import Measured, measured, with_numbers
from ispbench.netinfo import NetContext
from ispbench.netinfo.wifi import band_of
from ispbench.storage import Database
from ispbench.targets import DEFAULT_SERVICES, Service, parse_service, parse_services


@dataclass(frozen=True, slots=True)
class ScenarioInfo:
    scenario: Scenario
    runs: int
    last_at: datetime | None
    connections: tuple[str, ...] = ()
    """What it was measured through: ``Cabo``, ``Wi-Fi 6 (5 GHz)``."""


def scenario_infos(db: Database, *, include_archived: bool = False) -> list[ScenarioInfo]:
    stats = db.runs.stats()
    used: dict[str, list[ConnectionKind]] = defaultdict(list)
    for scenario_id, medium, standard, freq in db.runs.connections():
        if medium is not Medium.OTHER:
            used[scenario_id].append(ConnectionKind(medium, standard, band_of(freq)))
    found = []
    for scenario in db.scenarios.list(include_archived=include_archived):
        count, last = stats.get(scenario.id, (0, None))
        names = tuple(kind.name for kind in _distinct(used[scenario.id]))
        found.append(ScenarioInfo(scenario, count, parse_utc(last) if last else None, names))
    return found


# --- one scenario, several connections --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Connection:
    """The runs of a scenario through the same kind of connection, newest first."""

    key: str
    name: str
    items: tuple[Measured, ...]
    medium: Medium | None = None


def _distinct(kinds: Iterable[ConnectionKind]) -> list[ConnectionKind]:
    """Each one once, in the order the screens show them; one that knows less ("Wi-Fi 5 GHz")
    is the one that knows more ("Wi-Fi 6, 5 GHz"), when there is only one it can be."""
    every = sorted(set(kinds), key=lambda kind: kind.order)
    return [k for k in every if _best_known(k, every) == k]


def _best_known(kind: ConnectionKind, every: Sequence[ConnectionKind]) -> ConnectionKind:
    better = [k for k in every if k != kind and k.covers(kind)]
    # Only between the ones that know the most: "Wi-Fi" may be "Wi-Fi 5 GHz", and that, Wi-Fi 6.
    full = [k for k in better if not any(o != k and o.covers(k) for o in better)]
    return full[0] if len(full) == 1 else kind


def kinds_of(runs: Sequence[Run]) -> list[ConnectionKind | None]:
    """The connection of each run, oldest first. One that does not know it, like a run made with
    the network down, takes the one before it."""
    kinds = [connection_of(run) for run in runs]
    every = [k for k in dict.fromkeys(kinds) if k is not None]
    best = {k: _best_known(k, every) for k in every}
    last: ConnectionKind | None = next((best[k] for k in kinds if k is not None), None)
    found = []
    for kind in kinds:
        last = best[kind] if kind is not None else last
        found.append(last)
    return found


def connections(items: Sequence[Measured]) -> list[Connection]:
    """The runs (newest first) of each connection apart: the average of the cable with the Wi-Fi
    is the speed of nothing."""
    groups: dict[ConnectionKind | None, list[Measured]] = defaultdict(list)
    oldest_first = items[::-1]
    for item, kind in zip(oldest_first, kinds_of([m.run for m in oldest_first]), strict=True):
        groups[kind].append(item)
    ordered = sorted(groups.items(), key=lambda pair: pair[0].order if pair[0] else (9, 0, 0.0))
    return [
        Connection(
            kind.key if kind else "",
            kind.name if kind else tr("Conexão não registrada"),
            tuple(reversed(found)),
            kind.medium if kind else None,
        )
        for kind, found in ordered
    ]


ONLY = (Medium.ETHERNET, Medium.WIFI)
"""What the screens let people look at alone. The Wi-Fi puts its own limit and its own swings on
top of what the ISP delivers, so this is the choice that changes a conclusion the most."""


def by_medium(items: Iterable[Measured], medium: Medium | None) -> list[Measured]:
    """Only the runs by the cable, or by the Wi-Fi; ``None`` for all."""
    return [m for m in items if medium is None or m.run.iface_kind is medium]


def media_count(items: Iterable[Measured]) -> dict[Medium | None, int]:
    """How many runs there are by each medium, and in all (``None``)."""
    found: dict[Medium | None, int] = {None: 0, **dict.fromkeys(ONLY, 0)}
    for item in items:
        found[None] += 1
        if item.run.iface_kind in found and item.run.iface_kind is not None:
            found[item.run.iface_kind] += 1
    return found


def fastest_sentence(runs: Sequence[tuple[str, RunMetrics]]) -> str:
    """Of runs made one after the other, each through its own connection, which was faster and by
    how much. Empty without two speeds to compare."""
    speeds = [(m.download_mbps, name) for name, m in runs if m.download_mbps]
    if len(speeds) < 2:
        return ""
    speeds.sort(reverse=True)
    top, best = speeds[0]
    close = [name for speed, name in speeds if speed >= 0.95 * top]
    if len(close) == len(speeds):
        return tr("{names} empataram em velocidade nesta coleta.").format(names=listed(close))
    others = [
        tr("{name} ficou em {pct} disso").format(name=name, pct=textfmt.pct(100 * speed / top, 0))
        for speed, name in speeds[1:]
    ]
    return tr("Mais rápida nesta coleta: {name}, com {speed}. {others}.").format(
        name=best, speed=textfmt.mbps(top), others=listed(others)
    )


@dataclass(frozen=True, slots=True)
class Side:
    """One of the things a comparison or a report puts side by side: a scenario, or one of its
    connections when it was measured through more than one."""

    key: str
    name: str
    scenario: Scenario
    connection: str | None
    items: tuple[Measured, ...]


def sides(
    db: Database,
    scenario: Scenario,
    *,
    lan: bool = False,
    room: str | None = None,
    medium: Medium | None = None,
) -> list[Side]:
    """``room``: only what was measured there; without it, the whole home. ``medium``: only by the
    cable, or by the Wi-Fi."""
    items = measured(db, scenario_id=scenario.id, lan=lan, medium=medium)
    title = scenario.title
    if room is not None:
        items, title = [m for m in items if m.run.room == room], f"{title} · {room}"
    found = connections(items)
    if len(found) < 2:
        return [Side(scenario.id, title, scenario, None, tuple(items))]
    return [
        Side(f"{scenario.id}|{c.key}", f"{title} · {c.name}", scenario, c.name, c.items)
        for c in found
    ]


# --- the rooms of a home ----------------------------------------------------------------------


def clean_room(text: str | None) -> str | None:
    """A room as the person writes it, without spaces to spare; ``None`` when there is none."""
    name = " ".join((text or "").split())
    return name[:MAX_NAME] or None


_ROOM_WORDS = frozenset(
    (
        *("sala", "quarto", "suíte", "cozinha", "escritório", "banheiro", "varanda", "sacada"),
        *("corredor", "garagem", "lavanderia", "quintal", "bedroom", "kitchen", "office"),
        *("bathroom", "balcony", "hallway", "garage", "living"),
    )
)


def room_as_place(scenario: Scenario) -> str | None:
    """Up to 0.4.0 the place of a scenario was often a room ("Escritório, mesa"). What was written
    there is the name to offer now, and not the name of the home."""
    first = (scenario.location_label or "").split(",")[0].strip()
    return first if first and first.split()[0].casefold() in _ROOM_WORDS else None


def known_rooms(db: Database, scenario: Scenario) -> list[str]:
    """The rooms to offer: the ones measured, the last one first, then the others of the plan."""
    names = db.runs.rooms(scenario.id)
    plan = db.plans.get(scenario.plan_id)
    others = plan.room_names() if plan is not None else []
    if (place := room_as_place(scenario)) is not None:
        others.append(place)
    known = {name.casefold() for name in names}
    for name in others:
        if name.casefold() not in known:
            known.add(name.casefold())
            names.append(name)
    return names


def same_room(db: Database, scenario_id: str, text: str | None) -> str | None:
    """The room as it was written before: ``quarto`` is the ``Quarto`` already there."""
    name, scenario = clean_room(text), db.scenarios.get(scenario_id)
    if name is None or scenario is None:
        return name
    return next((k for k in known_rooms(db, scenario) if k.casefold() == name.casefold()), name)


def set_room(
    db: Database,
    run_ids: Sequence[str],
    room: str | None,
    spot: Point | None = None,
    plan_id: str | None = None,
    floor: str | None = None,
) -> int:
    """Say where runs were made. Returns how many changed."""
    return db.runs.set_room(run_ids, room, spot, plan_id, floor)


@dataclass(frozen=True, slots=True)
class RoomSide:
    """The runs made in one room through the same connection, newest first."""

    room: str | None
    connection: str
    connection_key: str
    items: tuple[Measured, ...]

    def _median(self, values: Iterable[float | None]) -> float | None:
        known = [v for v in values if v is not None]
        return statistics.median(known) if known else None

    @property
    def key(self) -> str:
        return f"{self.room or ''}|{self.connection_key}"

    @property
    def download_mbps(self) -> float | None:
        return self._median(m.metrics.download_mbps for m in self.items)

    @property
    def upload_mbps(self) -> float | None:
        return self._median(m.metrics.upload_mbps for m in self.items)

    @property
    def latency_ms(self) -> float | None:
        return self._median(m.metrics.latency_ms for m in self.items)

    @property
    def gateway_ms(self) -> float | None:
        return self._median(m.metrics.gateway_ms for m in self.items)

    @property
    def signal_dbm(self) -> float | None:
        return self._median(m.seen.signal_dbm for m in self.items)


def room_sides(items: Sequence[Measured]) -> list[RoomSide]:
    """The runs (newest first) of each room through each connection, the fastest download first:
    the order answers "where is the internet good?". The ones without a room come last. The cable
    is out: it is the same in the whole home, and would lift the room where it is plugged in."""
    found = []
    for connection in connections(items):
        if connection.medium is Medium.ETHERNET:
            continue
        by_room: dict[str | None, list[Measured]] = defaultdict(list)
        for item in connection.items:
            by_room[item.run.room].append(item)
        found += [
            RoomSide(room, connection.name, connection.key, tuple(runs))
            for room, runs in by_room.items()
        ]
    return sorted(found, key=lambda s: (s.room is None, -(s.download_mbps or 0.0), s.room or ""))


TRASH_DAYS = 30


@dataclass(frozen=True, slots=True)
class Discarded:
    item: Measured
    since: datetime


def trash(db: Database) -> list[Discarded]:
    """What can still come back, the last thrown away first."""
    found = db.runs.trash()
    since = {run.id: parse_utc(at) for run, at in found}
    return [Discarded(m, since[m.run.id]) for m in with_numbers(db, [run for run, _ in found])]


def empty_old_trash(db: Database, days: int = TRASH_DAYS) -> int:
    """Delete for good what has been in the trash for longer than that."""
    return db.runs.purge(before=format_utc(datetime.now(UTC) - timedelta(days=days)))


def move_runs(db: Database, run_ids: Sequence[str], scenario: Scenario) -> int:
    """Put runs in another scenario. The marks that compare a run with what its scenario declares
    ("this was 5 GHz, not 6") are made again for the new one. Returns how many moved."""
    found = [db.runs.get(run_id) for run_id in run_ids]
    moving = [r for r in found if r and r.scenario_id != scenario.id]
    count = _put(db, scenario, _marks(scenario, moving))
    for place in {scenario.id, *(r.scenario_id for r in moving)}:
        db.runs.mark_ports(place)
    return count


def recheck_marks(db: Database, scenario: Scenario) -> int:
    """After changing what a scenario declares: the same marks, made again for its own runs."""
    runs = db.runs.select(scenario_id=scenario.id)
    marks = _marks(scenario, runs)
    before = {r.id: sorted(r.flags) for r in runs}
    return _put(db, scenario, {k: v for k, v in marks.items() if v != before[k]})


def _marks(scenario: Scenario, runs: Iterable[Run]) -> dict[str, list[str]]:
    declared = {run_flags.BAND_MISMATCH, run_flags.MEDIUM_MISMATCH}
    return {
        run.id: sorted(
            (set(run.flags) - declared)
            | run_flags.mismatches(scenario, run.iface_kind, band_of(run.wifi_freq_mhz))
        )
        for run in runs
    }


def _put(db: Database, scenario: Scenario, marks: dict[str, list[str]]) -> int:
    db.runs.move(marks, scenario.id)
    return len(marks)


def scenes(db: Database, runs: Sequence[Run]) -> Scene:
    return Scene(
        computers={c.id: c for c in db.computers.list()},
        private=db.runs.private([r.id for r in runs]),
    )


@dataclass(frozen=True, slots=True)
class NewScene:
    """The runs of a scenario since something about the connection changed."""

    runs: tuple[Measured, ...]
    changes: tuple[Change, ...]

    @property
    def first(self) -> Measured:
        return self.runs[-1]


def new_scene(db: Database, items: Sequence[Measured]) -> NewScene | None:
    """Whether the last runs of a scenario (newest first) measure something else than the ones
    before them: another router, another computer. Mixed in one scenario, they average two
    connections into one that does not exist."""
    private = db.runs.private([m.run.id for m in items])
    marks = [_outline(m, private.get(m.run.id)) for m in items]
    for index in range(len(items) - 1):
        if marks[index] == marks[index + 1]:
            continue  # nearly always: the whole scene is only read where something differs
        pair = (items[index + 1], items[index])
        before, after = (scene(m.bundle, private.get(m.run.id)) for m in pair)
        found = [c for c in changes(before, after) if c.another_scene]
        if found:
            return NewScene(tuple(items[: index + 1]), tuple(found))
    return None


def _outline(item: Measured, private: RunPrivate | None) -> tuple[object, ...]:
    """What can make another scene (``environment.ANOTHER_SCENE``), without opening the run."""
    run = item.run
    return (
        run.computer_id,
        run.adapter_key or run.adapter_name,
        run.iface_kind,
        run.wifi_standard,
        run.wifi_width_mhz,
        private.ssid if private else None,
        private.gateway_mac if private else None,
        run.router_name,
        run.isp_asn,
        run.isp_name_seen,
        item.seen.dns,
        run_flags.VPN in run.flags,
    )


def run_verdicts(items: Sequence[Measured]) -> list[Verdict]:
    return verdicts([m.metrics for m in items], builtin_thresholds().uses, nat_type=nat_type(items))


def nat_type(items: Iterable[Measured]) -> str | None:
    """The kind of NAT of the connection, as the newest run that asked was told."""
    return next((m.seen.nat for m in items if m.seen.nat), None)


DNS_RUNS = 5
DNS_MIN_RUNS = 3
"""One run may catch a bad moment; three in a row are the DNS."""


@dataclass(frozen=True, slots=True)
class DnsNotice:
    server: str
    """Address of the DNS in use: hiding the notice is about this one, not about the next."""
    advice: DnsAdvice


def dns_notice(items: Sequence[Measured]) -> DnsNotice | None:
    """What the last runs (newest first) say about the DNS in use, if it is worth changing. Only
    runs with the same DNS count, so the notice goes away once the person changes it."""
    server: str | None = None
    same: list[RunMetrics] = []
    for item in items:
        if run_flags.VPN in item.run.flags:
            continue  # the DNS of the VPN, not of this connection
        used = item.seen.dns
        if used is None:
            continue
        if server is None:
            server = used
        if used != server or len(same) == DNS_RUNS:
            break
        same.append(item.metrics)
    if server is None or len(same) < DNS_MIN_RUNS:
        return None
    advice = dns_advice(same)
    return None if advice is None else DnsNotice(server, advice)


def summary_sentence(found: Sequence[Verdict]) -> str:
    return " ".join(part for part in summary_parts(found) if part)


def summary_parts(found: Sequence[Verdict]) -> tuple[str, str]:
    """The headline (``Sua conexão está boa para tudo.``, ``... exceto jogos online.``) and, when
    some use could not be rated, which."""
    rated = [v for v in found if v.level is not None]
    if not rated:
        return tr("Não deu para avaliar esta conexão: faltaram dados."), ""
    weak = [v for v in rated if v.level is not None and v.level <= Level.FAIR]
    unrated = [v for v in found if v.level is None]
    if len(weak) == len(rated):
        sentence = (
            tr("Sua conexão está fraca para todos os usos.")
            if not unrated
            else tr("Sua conexão está fraca para o que deu para avaliar.")
        )
    elif weak:
        sentence = tr("Sua conexão está boa para quase tudo, exceto {uses}.").format(
            uses=_joined(weak)
        )
    elif unrated:
        # "Good for everything" would vouch for uses nobody measured.
        sentence = tr("Sua conexão está boa para {uses}.").format(uses=_joined(rated))
    else:
        sentence = tr("Sua conexão está boa para tudo.")
    missing = ""
    if unrated:
        missing = tr("Faltaram dados para avaliar {uses}.").format(uses=_joined(unrated))
    return sentence, missing


def _joined(found: Sequence[Verdict]) -> str:
    names = [tr(v.rule.label) for v in found]
    return listed([n[0].lower() + n[1:] for n in names])


def listed(names: Sequence[str]) -> str:
    """``cabo, Wi-Fi 5 e Wi-Fi 6``."""
    return ", ".join(names[:-1]) + tr(" e ") + names[-1] if len(names) > 1 else "".join(names)


def plan_sentence(m: RunMetrics, scenario: Scenario | None) -> str:
    """``Chegaram 480 Mbps, 96% dos 500 Mbps do plano.`` Empty without a plan or a speed."""
    plan = scenario.plan_down_mbps if scenario else None
    share = plan_share(m.download_mbps, plan)
    if share is None:
        return ""
    return tr("Chegaram {speed}, {pct} dos {plan} do plano.").format(
        speed=textfmt.mbps(m.download_mbps), pct=textfmt.pct(share, 0), plan=textfmt.mbps(plan)
    )


NEARLY_ALL = 97.0
"""From this share of the plan on, nothing is missing that a limit would have to explain."""


def micro_text(m: RunMetrics) -> str:
    """``3 em 20 s, o maior de 0,36 s``."""
    if m.micro_cuts is None:
        return textfmt.DASH
    time = textfmt.seconds(m.micro_s)
    if not m.micro_cuts:
        return tr("nenhum em {time}").format(time=time)
    return tr("{n} em {time}, o maior de {longest}").format(
        n=m.micro_cuts, time=time, longest=textfmt.ms(m.micro_longest_ms)
    )


def micro_side(m: RunMetrics) -> str:
    """Whose they were; empty with none."""
    total, home = m.micro_cuts or 0, m.micro_home_cuts or 0
    if not total:
        return ""
    if home == total:
        return trn(
            "Foi no Wi-Fi ou no roteador, não na operadora.",
            "Todos foram no Wi-Fi ou no roteador, não na operadora.",
            total,
        )
    if not home:
        return tr("O roteador respondeu o tempo todo: veio de depois dele.")
    return tr("{home} no Wi-Fi ou no roteador, {rest} depois dele.").format(
        home=home, rest=total - home
    )


SERVICE_NEAR_MS = 30.0
SERVICE_FAR_MS = 80.0


def chosen_services(settings: Config) -> tuple[Service, ...]:
    """The person's list, or the usual one. A line that is not an address is left out."""
    if not settings.services_on:
        return ()
    found: list[str] = []
    for line in settings.services:
        with contextlib.suppress(ValueError):
            parse_service(line)
            found.append(line)
    return parse_services(found) if settings.services else DEFAULT_SERVICES


def service_distance(ms: float | None, internet_ms: float | None) -> str:
    """Whether a service answers from around here: how much longer it takes than the nearest
    servers of the internet do. In between, nothing is said."""
    if ms is None or internet_ms is None:
        return ""
    if ms - internet_ms < SERVICE_NEAR_MS:
        return tr("perto")
    return tr("longe") if ms - internet_ms >= SERVICE_FAR_MS else ""


def limit_sentence(m: RunMetrics, scenario: Scenario | None) -> str:
    """When the number is of the computer's port or of the Wi-Fi, and not of the ISP."""
    share = plan_share(m.download_mbps, scenario.plan_down_mbps if scenario else None)
    if m.limited_by is None or (share is not None and share >= NEARLY_ALL):
        return ""
    ceiling = textfmt.mbps(m.ceiling_mbps)
    if m.limited_by == PORT:
        return tr(
            "É o máximo que a porta de rede deixa medir (cerca de {ceiling}): a operadora pode "
            "estar entregando mais."
        ).format(ceiling=ceiling)
    return tr(
        "É perto do máximo que este Wi-Fi costuma passar (cerca de {ceiling}): a operadora pode "
        "estar entregando mais. Pelo cabo dá para saber."
    ).format(ceiling=ceiling)


def plan_share(value: float | None, plan: float | None) -> float | None:
    if value is None or not plan:
        return None
    return 100 * value / plan


# --- days and hours ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Day:
    day: date
    runs: int
    download_mbps: float | None
    download_low: float | None
    download_high: float | None
    latency_ms: float | None


def daily(items: Sequence[RunMetrics], days: int = 7, today: date | None = None) -> list[Day]:
    """One entry per calendar day, oldest first; days without runs stay, with ``runs=0``."""
    end = today or datetime.now().astimezone().date()
    by_day: dict[date, list[RunMetrics]] = defaultdict(list)
    for m in items:
        by_day[m.local_time.date()].append(m)
    found = []
    for offset in range(days - 1, -1, -1):
        current = end - timedelta(days=offset)
        runs = by_day.get(current, [])
        downloads = [v for m in runs if (v := m.download_mbps) is not None]
        latencies = [v for m in runs if (v := m.latency_ms) is not None]
        found.append(
            Day(
                current,
                len(runs),
                statistics.median(downloads) if downloads else None,
                min(downloads) if downloads else None,
                max(downloads) if downloads else None,
                statistics.median(latencies) if latencies else None,
            )
        )
    return found


def week_cells(
    items: Sequence[RunMetrics], plan_down_mbps: float | None
) -> tuple[dict[tuple[int, int], tuple[float, int]], float | None]:
    """``cells[(weekday, hour)] = (score, runs)``: the median download of that hour against the
    plan (or, without a plan, against the best downloads of the scenario). Shared with the report.
    """
    downloads = [m.download_mbps for m in items if m.download_mbps is not None]
    if not downloads:
        return {}, None
    reference = plan_down_mbps or percentile(downloads, 90) or 1.0
    by_cell: dict[tuple[int, int], list[float]] = defaultdict(list)
    for m in items:
        if m.download_mbps is not None:
            by_cell[(m.local_time.weekday(), m.local_time.hour)].append(m.download_mbps)
    cells = {
        key: (min(1.0, statistics.median(values) / reference), len(values))
        for key, values in by_cell.items()
    }
    return cells, reference


# --- the connection now -----------------------------------------------------------------------


def connection_sentence(context: NetContext) -> str:
    """``Você está no Wi-Fi 6 (5 GHz), sinal bom.`` or ``Você está no cabo, a 1.000 Mbps.``"""
    if not context.connected:
        return tr("Não encontrei uma conexão de rede ativa.")
    if context.iface_kind is Medium.WIFI and context.wifi is not None:
        wifi = context.wifi
        name = STANDARD_LABELS[wifi.standard] if wifi.standard else tr("Wi-Fi")
        band = band_text(wifi.band_ghz)
        text = tr("Você está no {name}").format(name=name)
        if band:
            text += f" ({band})"
        word = signal_word(wifi.rssi_dbm)
        if word:
            text += tr(", sinal {word}").format(word=word)
        return text + "."
    if context.iface_kind is Medium.ETHERNET:
        if context.link_mbps:
            return tr("Você está no cabo, a {speed}.").format(speed=textfmt.mbps(context.link_mbps))
        return tr("Você está no cabo de rede.")
    if context.iface_kind is Medium.CELLULAR:
        return tr("Você está numa conexão de celular.")
    return tr("Você está conectado.")


def suggest_title(
    *,
    isp: str | None,
    plan_down_mbps: float | None,
    medium: Medium,
    standard: WifiStandard | None = None,
    band_ghz: float | None = None,
    location: str | None = None,
) -> str:
    """``Claro · Casa``: the ISP and the home, short enough for a list. Without a home, the plan
    tells one scenario from another: ``Claro 500 Mega``."""
    parts = []
    head = (isp or "").strip()
    if plan_down_mbps and not (location and location.strip()):
        mega = tr("{n} Mega").format(n=f"{plan_down_mbps:g}")
        head = f"{head} {mega}".strip()
    if head:
        parts.append(head)
    if medium is Medium.WIFI:
        name = STANDARD_LABELS[standard] if standard else tr("Wi-Fi")
        if band_ghz and not standard:
            name += f" {band_text(band_ghz)}"
        parts.append(name)
    elif medium is Medium.ETHERNET:
        parts.append(tr("Cabo"))
    elif medium is Medium.CELLULAR:
        parts.append(tr("Celular"))
    if location and location.strip():
        parts.append(location.strip())
    return " · ".join(parts) or tr("Minha internet")


__all__ = [
    "Connection",
    "Day",
    "Discarded",
    "DnsNotice",
    "Measured",
    "NewScene",
    "RoomSide",
    "ScenarioInfo",
    "Side",
    "band_text",
    "by_medium",
    "clean_room",
    "connection_sentence",
    "connections",
    "daily",
    "dns_notice",
    "empty_old_trash",
    "fastest_sentence",
    "known_rooms",
    "limit_sentence",
    "listed",
    "measured",
    "media_count",
    "move_runs",
    "nat_type",
    "new_scene",
    "plan_sentence",
    "plan_share",
    "recheck_marks",
    "room_as_place",
    "room_sides",
    "run_verdicts",
    "same_room",
    "scenario_infos",
    "scenes",
    "set_room",
    "sides",
    "signal_word",
    "suggest_title",
    "summary_sentence",
    "trash",
    "week_cells",
]
