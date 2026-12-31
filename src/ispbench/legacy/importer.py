"""Import of the JSONL files written by the old Bash tool (docs/plano/04-dados.md, 4.8).

Each ``Dataset_<label>.jsonl`` becomes a scenario; each line, a run with method version 0. Personal
data (public IP, coordinates, host name, distance to the server) is dropped on the way in. Failures
stay failures: an empty speedtest is a failed test, an unreachable target has no RTT, never 0 ms.

Importing the same files again adds only the lines that are new: run ids are derived from the
label and the timestamp of each line.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ispbench.domain.enums import (
    AccessTech,
    Direction,
    Medium,
    Origin,
    Phase,
    ProbeKind,
    Profile,
    ResultStatus,
    RunStatus,
    ThroughputKind,
    Trigger,
    WifiStandard,
)
from ispbench.domain.ids import uuid7_from
from ispbench.domain.models import (
    LatencySeries,
    RouteHop,
    RouteTrace,
    Run,
    RunBundle,
    Scenario,
    ThroughputTest,
)
from ispbench.i18n import tr

LEGACY_TZ = "America/Sao_Paulo"
"""The old tool wrote local times without a zone; the data confirms UTC-3 (chapter 4.8)."""

LEGACY_APP_VERSION = "legacy-bash"

# Old target names → (target id of the new catalog, address the old script used).
LEGACY_TARGETS: dict[str, tuple[str, str]] = {
    "Google_DNS": ("google", "8.8.8.8"),
    "Cloudflare": ("cloudflare", "1.1.1.1"),
    "Quad9_Sec": ("quad9", "9.9.9.9"),
    "NIC_BR_SP": ("nicbr", "200.160.2.3"),
    "Riot_Games_BR": ("riot", "104.160.152.3"),
    "Valve_CS2_BR": ("valve", "103.10.104.1"),
    "AWS_SaoPaulo": ("aws-sa", "dynamodb.sa-east-1.amazonaws.com"),
    "AWS_Virginia_EUA": ("aws-us", "dynamodb.us-east-1.amazonaws.com"),
}

RATE_LIMITED_TARGETS = frozenset({"nicbr"})
"""Targets known to limit ICMP replies: their loss is not the user's network (chapter 1)."""

_FILE_LABEL = re.compile(r"^Dataset_(.+)\.jsonl$", re.IGNORECASE)
_TIMESTAMP_FORMAT = "%Y-%m-%d_%H-%M-%S"
# Fields of the speedtest server kept in raw_json. Left out: lat/lon (with "d", the distance to the
# user, they point at where the user was) and anything about the client.
_SERVER_FIELDS = ("id", "name", "sponsor", "country", "cc", "host", "url", "latency")


class LegacyFormatError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class LineError:
    line: int
    message: str


@dataclass(slots=True)
class LegacyFile:
    path: Path
    label: str
    records: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    """``(line number, parsed record)``."""
    errors: list[LineError] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class FilePlan:
    """What importing one file will do."""

    source: LegacyFile
    scenario: Scenario
    scenario_exists: bool
    bundles: tuple[RunBundle, ...]
    errors: tuple[LineError, ...]


@dataclass(frozen=True, slots=True)
class FileReport:
    path: Path
    scenario_title: str
    scenario_created: bool
    runs_added: int
    runs_skipped: int
    errors: tuple[LineError, ...]


def label_from_path(path: Path) -> str:
    match = _FILE_LABEL.match(path.name)
    return match[1] if match else path.stem


def read_file(path: Path) -> LegacyFile:
    """Parse a JSONL file, keeping going past bad lines (they are reported, not fatal)."""
    result = LegacyFile(path=path, label=label_from_path(path))
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError as exc:
                result.errors.append(
                    LineError(number, tr("JSON inválido: {msg}").format(msg=exc.msg))
                )
                continue
            if not isinstance(record, dict) or "timestamp" not in record:
                result.errors.append(LineError(number, tr("registro sem o campo timestamp")))
                continue
            try:
                parse_timestamp(record["timestamp"])
            except LegacyFormatError as exc:
                result.errors.append(LineError(number, str(exc)))
                continue
            result.records.append((number, record))
    return result


def parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str):
        raise LegacyFormatError(tr("timestamp inválido: {value!r}").format(value=value))
    try:
        naive = datetime.strptime(value, _TIMESTAMP_FORMAT)  # noqa: DTZ007 (zone set below)
    except ValueError:
        raise LegacyFormatError(
            tr("timestamp fora do formato AAAA-MM-DD_HH-MM-SS: {value!r}").format(value=value)
        ) from None
    return naive.replace(tzinfo=ZoneInfo(LEGACY_TZ))


def _utc_text(moment: datetime) -> str:
    return moment.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _ts_ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _medium_of_interface(name: Any) -> Medium:
    text = str(name or "").lower()
    if text.startswith(("wl", "wifi", "ath", "wlan")):
        return Medium.WIFI
    if text.startswith(("en", "eth")):
        return Medium.ETHERNET
    if text.startswith(("ww", "rmnet")):
        return Medium.CELLULAR
    return Medium.OTHER


def _label_tokens(label: str) -> set[str]:
    return {t for t in re.split(r"[_\-\s.]+", label.lower()) if t}


def _title(label: str) -> str:
    return re.sub(r"[_\-]+", " ", label).strip() or label


def scenario_for(source: LegacyFile, scenario_id: str, now: str) -> Scenario:
    """The scenario suggested for a file. Only what the data leaves no doubt about is filled in."""
    records = [r for _, r in source.records]
    isps = Counter(
        str(isp)
        for r in records
        if (isp := _dict(_dict(r.get("speedtest")).get("client")).get("isp"))
    )
    media = Counter(_medium_of_interface(r.get("interface")) for r in records)
    medium = media.most_common(1)[0][0] if media else Medium.OTHER
    tokens = _label_tokens(source.label)

    band: float | None = None
    if medium is Medium.WIFI:
        if "2g" in tokens or "2.4g" in tokens:
            band = 2.4
        elif "5g" in tokens:
            band = 5.0
    standard = None
    if "wifi6e" in tokens:
        standard = WifiStandard.WIFI6E
    elif "wifi6" in tokens:
        standard = WifiStandard.WIFI6
    access = None
    if "coaxial" in tokens or "cabo" in tokens:
        access = AccessTech.CABLE
    elif "fibra" in tokens or "fiber" in tokens:
        access = AccessTech.FIBER

    return Scenario(
        id=scenario_id,
        title=_title(source.label),
        description=tr("Importado da ferramenta antiga (arquivo {name}).").format(
            name=source.path.name
        ),
        isp_name=isps.most_common(1)[0][0] if isps else None,
        access_tech=access,
        medium=medium,
        wifi_standard=standard,
        wifi_band_ghz=band,
        origin=Origin.LEGACY,
        created_at=now,
        updated_at=now,
    )


def _latency_series(name: str, summary: Any, samples: int | None) -> LatencySeries | None:
    if not isinstance(summary, dict):
        return None
    target_id, address = LEGACY_TARGETS.get(name, (_slug(name), ""))
    loss = _number(summary.get("loss_percent"))
    if loss is None:
        return None
    loss = min(max(loss, 0.0), 100.0)
    sent = samples if samples and samples > 0 else 0
    received = round(sent * (1 - loss / 100)) if sent else 0
    flags: list[str] = []
    unreachable = loss >= 100.0
    if unreachable:
        flags.append("icmp_unreachable")
    elif target_id in RATE_LIMITED_TARGETS and loss > 0:
        flags.append("icmp_rate_limit_suspected")

    def rtt(key: str) -> float | None:
        # The old tool wrote 0 for every statistic of an unreachable target.
        return None if unreachable else _number(summary.get(key))

    return LatencySeries(
        target_id=target_id,
        address=address or None,
        probe=ProbeKind.ICMP,
        ip_version=4,
        phase=Phase.IDLE,
        sent=sent,
        received=received,
        loss_pct=loss,
        rtt_min_ms=rtt("min"),
        rtt_max_ms=rtt("max"),
        rtt_mean_ms=rtt("avg"),
        # iputils' mdev is the standard deviation of the RTTs. It is not jitter.
        rtt_stdev_ms=rtt("mdev"),
        flags=tuple(flags),
    )


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "unknown"


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def _route(name: str, report: Any) -> RouteTrace | None:
    body = _dict(report).get("report")
    if not isinstance(body, dict):
        return None
    meta = _dict(body.get("mtr"))
    # mtr names the computer it ran on ("src"); that name never enters the database.
    local_name = str(meta.get("src") or "")
    target_id, address = LEGACY_TARGETS.get(name, (_slug(name), ""))
    destination = str(meta.get("dst") or address or "") or None
    hops: list[RouteHop] = []
    for hub in body.get("hubs") or []:
        if not isinstance(hub, dict):
            continue
        number = hub.get("count")
        if not isinstance(number, int) or number < 1:
            continue
        host = str(hub.get("host") or "")
        if local_name and host == local_name:
            # The reply came from this computer itself (the network was down at that moment).
            host = "localhost"
        sent = hub.get("Snt") if isinstance(hub.get("Snt"), int) else None
        loss = _number(hub.get("Loss%"))
        silent = host in ("", "???")
        hops.append(
            RouteHop(
                hop=number,
                address=host if _is_ip(host) else None,
                hostname=None if silent or _is_ip(host) else host,
                sent=sent,
                received=None if sent is None or loss is None else round(sent * (1 - loss / 100)),
                loss_pct=None if loss is None else min(max(loss, 0.0), 100.0),
                rtt_last_ms=None if silent else _number(hub.get("Last")),
                rtt_best_ms=None if silent else _number(hub.get("Best")),
                rtt_avg_ms=None if silent else _number(hub.get("Avg")),
                rtt_worst_ms=None if silent else _number(hub.get("Wrst")),
                rtt_stdev_ms=None if silent else _number(hub.get("StDev")),
            )
        )
    reached: bool | None = None
    if destination and _is_ip(destination) and hops:
        reached = hops[-1].address == destination and (hops[-1].loss_pct or 0) < 100
    tests = meta.get("tests")
    return RouteTrace(
        target_id=target_id,
        address=destination,
        phase=Phase.IDLE,
        tool="mtr",
        probes_per_hop=tests if isinstance(tests, int) else None,
        reached=reached,
        hops=tuple(hops),
    )


def _throughput(speedtest: Any) -> tuple[tuple[ThroughputTest, ...], str | None]:
    """Download and upload tests, and the ISP name the speedtest saw."""
    data = _dict(speedtest)
    client = _dict(data.get("client"))
    isp_seen = str(client["isp"]) if client.get("isp") else None
    down = _number(data.get("download"))
    up = _number(data.get("upload"))
    if not down and not up:
        failed = tuple(
            ThroughputTest(
                kind=ThroughputKind.INTERNET,
                provider="ookla",
                direction=direction,
                status=ResultStatus.FAILED,
                error="legacy: speedtest-cli returned no result",
            )
            for direction in (Direction.DOWNLOAD, Direction.UPLOAD)
        )
        return failed, isp_seen

    server = _dict(data.get("server"))
    raw_server = {k: server[k] for k in _SERVER_FIELDS if k in server}
    raw = {
        "download_bps": data.get("download"),
        "upload_bps": data.get("upload"),
        "ping_ms": data.get("ping"),
        "timestamp": data.get("timestamp"),
        "bytes_sent": data.get("bytes_sent"),
        "bytes_received": data.get("bytes_received"),
        "server": raw_server,
    }
    sponsor, place = server.get("sponsor"), server.get("name")
    name = f"{sponsor} ({place})" if sponsor and place else (sponsor or place)
    location = ", ".join(str(p) for p in (place, server.get("cc")) if p) or None
    tests = []
    for direction, bps, size in (
        (Direction.DOWNLOAD, down, data.get("bytes_received")),
        (Direction.UPLOAD, up, data.get("bytes_sent")),
    ):
        ok = bool(bps)
        tests.append(
            ThroughputTest(
                kind=ThroughputKind.INTERNET,
                provider="ookla",
                direction=direction,
                status=ResultStatus.OK if ok else ResultStatus.FAILED,
                server_id=str(server["id"]) if server.get("id") is not None else None,
                server_name=str(name) if name else None,
                server_location=location,
                bytes=size if isinstance(size, int) and size >= 0 else None,
                mbps_mean=bps / 1e6 if ok and bps else None,
                error=None if ok else "legacy: speedtest-cli returned no result",
                raw=raw,
            )
        )
    return tuple(tests), isp_seen


def run_id_for(label: str, record: dict[str, Any]) -> str:
    moment = parse_timestamp(record.get("timestamp"))
    return str(uuid7_from(_ts_ms(moment), "legacy-run", label, str(record["timestamp"])))


def convert(label: str, record: dict[str, Any], scenario_id: str) -> RunBundle:
    """One line of the old tool as a run with all its results."""
    moment = parse_timestamp(record.get("timestamp"))
    samples = record.get("samples") if isinstance(record.get("samples"), int) else None

    latency: list[LatencySeries] = []
    missing: list[str] = []
    for name, summary in _dict(record.get("ping_data")).items():
        series = _latency_series(name, summary, samples)
        if series is None:
            missing.append(name)
        else:
            latency.append(series)
    routes = [
        trace
        for name, report in _dict(record.get("mtr_data")).items()
        if (trace := _route(name, report)) is not None
    ]
    throughput, isp_seen = _throughput(record.get("speedtest"))

    flags = ["legacy_import"]
    speed_failed = any(t.status is ResultStatus.FAILED for t in throughput)
    if speed_failed:
        flags.append("speedtest_failed")
    if missing:
        flags.append("legacy_target_missing")
    status = RunStatus.PARTIAL if speed_failed or missing else RunStatus.OK

    link = _number(record.get("link_speed_mbps"))
    context: dict[str, Any] = {
        "legacy": {
            "label": label,
            "interface": record.get("interface"),
            "samples": samples,
            "timestamp_local": record.get("timestamp"),
        }
    }
    if missing:
        context["legacy"]["missing_targets"] = sorted(missing)

    run = Run(
        id=run_id_for(label, record),
        scenario_id=scenario_id,
        profile=Profile.LEGACY,
        trigger=Trigger.IMPORTED,
        status=status,
        started_at=_utc_text(moment),
        local_tz=LEGACY_TZ,
        app_version=LEGACY_APP_VERSION,
        method_version=0,
        os="linux",
        iface_kind=_medium_of_interface(record.get("interface")),
        # 0 meant "could not read it" in the old tool.
        link_mbps=link if link else None,
        isp_name_seen=isp_seen,
        flags=tuple(flags),
        context=context,
    )
    return RunBundle(run=run, latency=tuple(latency), throughput=throughput, routes=tuple(routes))
