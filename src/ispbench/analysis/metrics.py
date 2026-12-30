"""The numbers of one run, as people read them (docs/plano/03-metodologia.md, 3.9).

Every metric is computed from the stored summaries, so it is the same in the command line, the
app, the comparison and the report. A metric the run could not measure is ``None``.

Runs imported from the old tool (method version 0) only kept the mean of each ping series, not
the median: for them, latency uses the mean and ``approximate`` says so.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from ispbench.analysis.ceiling import ceiling_mbps, limited_by
from ispbench.analysis.microcuts import RATE
from ispbench.analysis.stats import median, percentile
from ispbench.domain import (
    Direction,
    EventKind,
    LatencySeries,
    Phase,
    ProbeKind,
    Profile,
    ResultStatus,
    RunBundle,
    ThroughputKind,
)
from ispbench.domain import flags as run_flags
from ispbench.domain.clock import parse_utc
from ispbench.i18n import N_
from ispbench.targets import (
    DNS_PUBLIC,
    DNS_PUBLIC_NEW,
    DNS_SYSTEM,
    DNS_SYSTEM_NEW,
    GATEWAY,
    ISP_EDGE,
    PARTNER,
    Category,
    builtin_catalog,
)

FORMULAS = 1
"""Goes up when a formula below changes, so the summaries already kept are made again."""
REFERENCES = ("cloudflare", "google", "quad9")
LOAD_TARGET = "cloudflare"
GAMES = ("valve-gru", "aws-sa")
"""Games: the Steam relays in São Paulo; the São Paulo data center when they are missing."""
INTERNATIONAL = ("aws-us",)
_DNS = (DNS_SYSTEM, DNS_PUBLIC, DNS_SYSTEM_NEW, DNS_PUBLIC_NEW)
_IDLE = (Phase.IDLE, Phase.STABILITY)
_BAD_ICMP = {run_flags.ICMP_RATE_LIMIT_SUSPECTED, run_flags.ICMP_UNREACHABLE}

BUFFERBLOAT_GRADES = (("A", 5.0), ("B", 30.0), ("C", 60.0), ("D", 200.0))
"""Upper limits in ms of added latency under load; F above the last (3.9, to be calibrated)."""


def bufferbloat_grade(added_ms: float | None) -> str | None:
    if added_ms is None:
        return None
    for grade, limit in BUFFERBLOAT_GRADES:
        if added_ms < limit:
            return grade
    return "F"


@dataclass(frozen=True, slots=True)
class RunMetrics:
    run_id: str
    scenario_id: str
    started_at: str
    local_time: datetime
    method_version: int
    download_mbps: float | None = None
    download_p90_mbps: float | None = None
    worst_second_mbps: float | None = None
    """The slowest whole second of the download, the warm-up aside."""
    steadiness_pct: float | None = None
    """How close the bad moments of the download come to the usual ones: the 10th percentile over
    the median, second by second."""
    upload_mbps: float | None = None
    upload_p90_mbps: float | None = None
    latency_ms: float | None = None
    """Median round trip to the reference targets (Cloudflare, Google, Quad9) while idle."""
    latency_p95_ms: float | None = None
    jitter_ms: float | None = None
    loss_pct: float | None = None
    max_loss_burst: int | None = None
    gateway_ms: float | None = None
    gateway_p95_ms: float | None = None
    gateway_loss_pct: float | None = None
    isp_edge_ms: float | None = None
    loaded_download_ms: float | None = None
    loaded_upload_ms: float | None = None
    bufferbloat_ms: float | None = None
    bufferbloat_grade: str | None = None
    dns_system_ms: float | None = None
    dns_public_ms: float | None = None
    dns_system_new_ms: float | None = None
    """For sites few people open, which the server has to go and look up."""
    dns_system_new_loss_pct: float | None = None
    """Questions it did not answer in two seconds."""
    dns_public_new_ms: float | None = None
    dns_public_new_loss_pct: float | None = None
    web_ms: float | None = None
    games_ms: float | None = None
    games_p95_ms: float | None = None
    games_jitter_ms: float | None = None
    games_loss_pct: float | None = None
    international_ms: float | None = None
    ipv4_ms: float | None = None
    ipv6_ms: float | None = None
    lan_download_mbps: float | None = None
    """From the partner computer of the same home; never mixed with the internet's."""
    lan_upload_mbps: float | None = None
    partner_ms: float | None = None
    partner_p95_ms: float | None = None
    partner_jitter_ms: float | None = None
    partner_loss_pct: float | None = None
    outages: int = 0
    outage_s: float = 0.0
    approximate: bool = False
    flags: tuple[str, ...] = ()
    speed_provider: str | None = None
    """Who served the internet speed test: M-Lab and Cloudflare do not measure alike."""
    micro_s: float | None = None
    """For how long micro-cuts were looked for."""
    micro_cuts: int | None = None
    """Moments of a tenth of a second or more without anything from the internet."""
    micro_home_cuts: int | None = None
    """Of those, how many the router was silent in too."""
    micro_longest_ms: float | None = None
    micro_per_min: float | None = None
    wifi_rate_mbps: float | None = None
    """What the Wi-Fi agreed to receive at, while downloading."""
    wifi_busy_pct: float | None = None
    """How much of the time the channel was taken by others."""
    wifi_noise_dbm: float | None = None
    wifi_retry_pct: float | None = None
    """Packets the card had to send again."""
    services: tuple[tuple[str, float | None], ...] = ()
    """How long each service took to pick up, in the order of the person's list."""
    ceiling_mbps: float | None = None
    """The most the cable's port or the Wi-Fi lets a download show (``analysis.ceiling``)."""
    limited_by: str | None = None
    """``port`` or ``wifi`` when the download came close to that."""

    @property
    def peaks_ms(self) -> float | None:
        """How much longer the bad moments take than the usual ones."""
        if self.latency_p95_ms is None or self.latency_ms is None:
            return None
        return round(max(0.0, self.latency_p95_ms - self.latency_ms), 3)

    @property
    def stability(self) -> float | None:
        """From 0 to 100 (``analysis.stability``)."""
        from ispbench.analysis.stability import stability

        found = stability(self)
        return None if found is None else found.score

    def get(self, name: str) -> float | None:
        value = getattr(self, name)
        return None if value is None else float(value)

    @classmethod
    def numeric_fields(cls) -> tuple[str, ...]:
        skip = {"run_id", "scenario_id", "started_at", "local_time", "method_version", "flags"}
        skip |= {"speed_provider", "ceiling_mbps", "limited_by", "services", "micro_s"}
        return tuple(f.name for f in fields(cls) if f.name not in skip and f.name != "approximate")


def _rtt(series: LatencySeries) -> float | None:
    return series.rtt_p50_ms if series.rtt_p50_ms is not None else series.rtt_mean_ms


def _pick(
    series: list[LatencySeries],
    target_ids: tuple[str, ...] | str,
    *,
    phases: tuple[Phase, ...] = _IDLE,
    version: int | None = 4,
) -> list[LatencySeries]:
    """Series of the targets, ICMP first; TCP when ICMP is missing or limited at the target."""
    wanted = (target_ids,) if isinstance(target_ids, str) else target_ids
    chosen: list[LatencySeries] = []
    for target in wanted:
        candidates = [
            s
            for s in series
            if s.target_id == target
            and s.phase in phases
            and (version is None or s.ip_version == version)
            and s.sent > 0
        ]
        icmp = [s for s in candidates if s.probe is ProbeKind.ICMP and not _BAD_ICMP & set(s.flags)]
        tcp = [s for s in candidates if s.probe is ProbeKind.TCP]
        chosen.extend(icmp or tcp)
    return chosen


def _median_of(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return None if not present else round(median(present) or 0.0, 3)


def _loss(series: list[LatencySeries]) -> float | None:
    sent = sum(s.sent for s in series)
    if sent == 0:
        return None
    return round(100 * (sent - sum(s.received for s in series)) / sent, 3)


def local_time(started_at: str, zone: str) -> datetime:
    try:
        tz = ZoneInfo(zone)
    except Exception:
        tz = ZoneInfo("UTC")
    return parse_utc(started_at).astimezone(tz)


def _block(context: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    found = context.get(name)
    return found if isinstance(found, Mapping) else {}


def _number(block: Mapping[str, Any], name: str) -> float | None:
    value = block.get(name)
    return float(value) if isinstance(value, int | float) else None


def _micro(bundle: RunBundle) -> dict[str, Any]:
    """The micro-cuts, from the events of the run: they are found while it is made."""
    looked = next(
        (s for s in bundle.latency if s.phase is Phase.MICRO and s.target_id == LOAD_TARGET), None
    )
    if looked is None or not looked.received:
        return {}  # not looked for, or a server that does not answer a ping
    seconds = looked.sent / RATE
    cuts = [
        e
        for e in bundle.events
        if e.kind is EventKind.MICRO_CUT and e.detail.get("target") == LOAD_TARGET
    ]
    return {
        "micro_s": seconds,
        "micro_cuts": len(cuts),
        "micro_home_cuts": sum(bool(e.detail.get("home")) for e in cuts),
        "micro_longest_ms": max((float(e.duration_ms or 0) for e in cuts), default=None),
        "micro_per_min": round(60 * len(cuts) / seconds, 2),
    }


WARMUP_MS = 2000
SHORT_WARMUP_MS = 1000
SHORTEST = 4
"""Whole seconds after the warm-up for a test to say how steady it was."""


def seconds_of(samples: Sequence[tuple[int, float]]) -> list[float]:
    """The speed of each whole second of a test, from its intervals of 250 ms, without the start,
    when the server is still speeding up. Empty for a test too short to tell."""
    if len(samples) < 2:
        return []
    start = samples[0][0]
    warmup = WARMUP_MS if samples[-1][0] - start > 7000 else SHORT_WARMUP_MS
    seconds: dict[int, list[float]] = {}
    for t_ms, mbps in samples:
        if t_ms - start >= warmup:
            seconds.setdefault((t_ms - start - warmup) // 1000, []).append(mbps)
    # The last one is usually cut short, and one with a single interval says too little.
    whole = [sum(v) / len(v) for v in seconds.values() if len(v) >= 3]
    return whole if len(whole) >= SHORTEST else []


def _steady(bundle: RunBundle) -> dict[str, Any]:
    found = [
        seconds
        for t in bundle.throughput
        if t.kind is ThroughputKind.INTERNET
        and t.direction is Direction.DOWNLOAD
        and t.status is ResultStatus.OK
        and (seconds := seconds_of(t.samples))
    ]
    if not found:
        return {}
    middle = [median(seconds) or 0.0 for seconds in found]
    low = [percentile(seconds, 10) or 0.0 for seconds in found]
    shares = [100 * a / b for a, b in zip(low, middle, strict=True) if b > 0]
    return {
        "worst_second_mbps": round(min(min(seconds) for seconds in found), 2),
        "steadiness_pct": _median_of([*shares]),
    }


def run_metrics(bundle: RunBundle) -> RunMetrics:
    run = bundle.run
    series = list(bundle.latency)
    approximate = run.method_version == 0
    # A sweep sends a dozen probes to each target: one lost would read as a loss of 8%.
    few_probes = run.profile is Profile.SWEEP

    def speed(
        direction: Direction, kind: ThroughputKind = ThroughputKind.INTERNET
    ) -> tuple[float | None, float | None]:
        ok = [
            t
            for t in bundle.throughput
            if t.direction is direction and t.kind is kind and t.status is ResultStatus.OK
        ]
        values = [t.mbps_p50 if t.mbps_p50 is not None else t.mbps_mean for t in ok]
        return _median_of(values), _median_of([t.mbps_p90 for t in ok])

    down, down90 = speed(Direction.DOWNLOAD)
    up, up90 = speed(Direction.UPLOAD)
    references = _pick(series, REFERENCES)
    gateway = _pick(series, GATEWAY)
    edge = _pick(series, ISP_EDGE)
    games = next((found for target in GAMES if (found := _pick(series, target))), [])
    load_idle = _pick(series, LOAD_TARGET)
    # Without a transfer there was no load: those probes measured an idle connection, and
    # counting them would grade the bufferbloat "A" exactly when nothing is known about it.
    loaded_dl = _pick(series, LOAD_TARGET, phases=(Phase.DOWNLOAD,)) if down is not None else []
    loaded_ul = _pick(series, LOAD_TARGET, phases=(Phase.UPLOAD,)) if up is not None else []
    idle_ms = _median_of([_rtt(s) for s in load_idle])
    dl_ms = _median_of([_rtt(s) for s in loaded_dl])
    ul_ms = _median_of([_rtt(s) for s in loaded_ul])
    added = [v - idle_ms for v in (dl_ms, ul_ms) if v is not None and idle_ms is not None]
    bloat = round(max(0.0, max(added)), 3) if added else None
    outages = [e for e in bundle.events if e.kind is EventKind.OUTAGE]
    partner = [s for s in series if s.target_id == PARTNER and s.phase in _IDLE]
    web_ids = tuple(t.id for t in builtin_catalog().targets if t.category is Category.WEB)
    web = [s for s in series if s.target_id in web_ids and s.probe is ProbeKind.HTTPS]
    dns = {name: [s for s in series if s.target_id == name] for name in _DNS}
    # What was agreed during the download, when the card says; at rest it settles for less.
    radio = _block(run.context, "radio")
    in_use = _number(radio, "rx_load_mbps")
    rates = [r for r in (in_use, run.wifi_rx_mbps, run.wifi_tx_mbps) if r is not None]
    rates = [in_use] if in_use is not None else rates
    micro = _micro(bundle)
    names = _block(run.context, "services")
    ceiling = ceiling_mbps(run.iface_kind, run.link_mbps, max(rates, default=None), down)
    return RunMetrics(
        run_id=run.id,
        scenario_id=run.scenario_id,
        started_at=run.started_at,
        local_time=local_time(run.started_at, run.local_tz),
        method_version=run.method_version,
        speed_provider=next(
            (
                t.provider
                for t in bundle.throughput
                if t.kind is ThroughputKind.INTERNET and t.status is ResultStatus.OK
            ),
            None,
        ),
        download_mbps=down,
        download_p90_mbps=down90,
        upload_mbps=up,
        upload_p90_mbps=up90,
        latency_ms=_median_of([_rtt(s) for s in references]),
        latency_p95_ms=_median_of([s.rtt_p95_ms for s in references]),
        jitter_ms=_median_of([s.jitter_ms for s in references]),
        loss_pct=None if few_probes else _loss(references),
        max_loss_burst=max((s.max_loss_burst or 0 for s in references), default=None),
        gateway_ms=_median_of([_rtt(s) for s in gateway]),
        gateway_p95_ms=_median_of([s.rtt_p95_ms for s in gateway]),
        gateway_loss_pct=_loss(gateway),
        isp_edge_ms=_median_of([_rtt(s) for s in edge]),
        loaded_download_ms=dl_ms,
        loaded_upload_ms=ul_ms,
        bufferbloat_ms=bloat,
        bufferbloat_grade=bufferbloat_grade(bloat),
        dns_system_ms=_median_of([_rtt(s) for s in dns[DNS_SYSTEM]]),
        dns_public_ms=_median_of([_rtt(s) for s in dns[DNS_PUBLIC]]),
        dns_system_new_ms=_median_of([_rtt(s) for s in dns[DNS_SYSTEM_NEW]]),
        dns_system_new_loss_pct=_loss(dns[DNS_SYSTEM_NEW]),
        dns_public_new_ms=_median_of([_rtt(s) for s in dns[DNS_PUBLIC_NEW]]),
        dns_public_new_loss_pct=_loss(dns[DNS_PUBLIC_NEW]),
        web_ms=_median_of([_rtt(s) for s in web]),
        games_ms=_median_of([_rtt(s) for s in games]),
        games_p95_ms=_median_of([s.rtt_p95_ms for s in games]),
        games_jitter_ms=_median_of([s.jitter_ms for s in games]),
        games_loss_pct=None if few_probes else _loss(games),
        international_ms=_median_of([_rtt(s) for s in _pick(series, INTERNATIONAL)]),
        ipv4_ms=_median_of([_rtt(s) for s in _pick(series, REFERENCES, version=4)]),
        ipv6_ms=_median_of([_rtt(s) for s in _pick(series, REFERENCES, version=6)]),
        lan_download_mbps=speed(Direction.DOWNLOAD, ThroughputKind.LAN)[0],
        lan_upload_mbps=speed(Direction.UPLOAD, ThroughputKind.LAN)[0],
        partner_ms=_median_of([_rtt(s) for s in partner]),
        partner_p95_ms=_median_of([s.rtt_p95_ms for s in partner]),
        partner_jitter_ms=_median_of([s.jitter_ms for s in partner]),
        partner_loss_pct=_loss(partner),
        outages=len(outages),
        outage_s=round(sum((e.duration_ms or 0) for e in outages) / 1000, 3),
        approximate=approximate,
        **micro,
        **_steady(bundle),
        wifi_rate_mbps=in_use,
        wifi_busy_pct=_number(radio, "busy_pct"),
        wifi_noise_dbm=_number(radio, "noise_dbm"),
        wifi_retry_pct=_number(radio, "retry_pct"),
        services=tuple(
            (str(names.get(s.target_id, s.target_id)), _rtt(s))
            for s in series
            if s.phase is Phase.SERVICES
        ),
        ceiling_mbps=ceiling,
        limited_by=limited_by(run.iface_kind, down, ceiling),
        flags=run.flags,
    )


LABELS: dict[str, tuple[str, str]] = {
    "download_mbps": (N_("Download"), "Mbps"),
    "upload_mbps": (N_("Upload"), "Mbps"),
    "worst_second_mbps": (N_("Pior segundo do download"), "Mbps"),
    "steadiness_pct": (N_("Constância do download"), "%"),
    "plan_down_pct": (N_("Download em relação ao plano"), "%"),
    "plan_up_pct": (N_("Upload em relação ao plano"), "%"),
    "latency_ms": (N_("Latência"), "ms"),
    "latency_p95_ms": (N_("Latência p95"), "ms"),
    "jitter_ms": (N_("Jitter"), "ms"),
    "beyond_home_ms": (N_("Latência sem a casa"), "ms"),
    "ipv4_ms": (N_("Latência no IPv4"), "ms"),
    "ipv6_ms": (N_("Latência no IPv6"), "ms"),
    "loss_pct": (N_("Perda"), "%"),
    "stability": (N_("Estabilidade"), "0-100"),
    "peaks_ms": (N_("Picos de latência"), "ms"),
    "port_mbps": (N_("Porta do cabo"), "Mbps"),
    "max_loss_burst": (N_("Pacotes perdidos seguidos"), ""),
    "gateway_ms": (N_("Até o roteador"), "ms"),
    "isp_edge_ms": (N_("Até a operadora"), "ms"),
    "within_isp_ms": (N_("Do roteador à operadora"), "ms"),
    "beyond_isp_ms": (N_("Da operadora ao destino"), "ms"),
    "bufferbloat_ms": (N_("Bufferbloat"), "ms"),
    "micro_per_min": (N_("Microcortes por minuto"), ""),
    "loaded_download_ms": (N_("Latência baixando"), "ms"),
    "loaded_upload_ms": (N_("Latência enviando"), "ms"),
    "dns_system_ms": (N_("DNS do sistema"), "ms"),
    "dns_public_ms": (N_("DNS público"), "ms"),
    "dns_system_new_ms": (N_("DNS, sites menos visitados"), "ms"),
    "dns_system_new_loss_pct": (N_("DNS sem resposta"), "%"),
    "dns_public_new_ms": (N_("DNS público, sites menos visitados"), "ms"),
    "web_ms": (N_("Abrir uma página"), "ms"),
    "games_ms": (N_("Jogos (São Paulo)"), "ms"),
    "games_p95_ms": (N_("Jogos p95"), "ms"),
    "international_ms": (N_("EUA"), "ms"),
    "lan_download_mbps": (N_("Rede local, recebendo"), "Mbps"),
    "lan_upload_mbps": (N_("Rede local, enviando"), "Mbps"),
    "partner_ms": (N_("Latência na rede local"), "ms"),
    "partner_jitter_ms": (N_("Jitter na rede local"), "ms"),
    "outage_s": (N_("Tempo em queda"), "s"),
    "call_mos": (N_("Nota de chamada"), ""),
    "signal_dbm": (N_("Sinal do Wi-Fi"), "dBm"),
    "wifi_agreed_mbps": (N_("Velocidade combinada pelo Wi-Fi"), "Mbps"),
    "wifi_use_pct": (N_("Aproveitamento do Wi-Fi"), "%"),
    "wifi_noise_dbm": (N_("Ruído do Wi-Fi"), "dBm"),
    "wifi_busy_pct": (N_("Canal ocupado"), "%"),
    "wifi_retry_pct": (N_("Reenvios do Wi-Fi"), "%"),
    "ceiling_mbps": (N_("Teto da conexão"), "Mbps"),
}
"""Name and unit of each metric in the interface."""

HIGHER_IS_BETTER = frozenset(
    {
        "download_mbps",
        "upload_mbps",
        "download_p90_mbps",
        "upload_p90_mbps",
        "worst_second_mbps",
        "steadiness_pct",
        "plan_down_pct",
        "plan_up_pct",
        "stability",
        "port_mbps",
        "call_mos",
        "signal_dbm",
        "wifi_agreed_mbps",
        "wifi_use_pct",
        "ceiling_mbps",
        "lan_download_mbps",
        "lan_upload_mbps",
    }
)
