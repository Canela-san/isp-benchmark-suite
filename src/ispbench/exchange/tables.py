"""CSV for spreadsheets and JSON for other programs (docs/plano/04-dados.md, 4.6).

- **CSV**: one row per run with the main numbers. "Excel em português" uses ``;`` between columns,
  a decimal comma and UTF-8 with BOM, which is what Excel expects in Brazil; the international
  form uses ``,`` and a decimal point.
- **JSON Lines**: one document per run per line, described by the JSON Schema published with the
  documentation (``run.v1.schema.json``).

Neither includes the SSID, the BSSID or anything else of ``run_private``.
"""

from __future__ import annotations

import csv
import dataclasses
import json
from collections.abc import Iterable, Iterator
from enum import StrEnum
from pathlib import Path
from typing import Any, TextIO

from ispbench.analysis.metrics import RunMetrics, run_metrics
from ispbench.domain import RunBundle, Scenario
from ispbench.domain.models import DECIDING
from ispbench.environment import computer_name, signal_of
from ispbench.exchange.ispbench_file import ExportOptions, anonymize

JSON_FORMAT_VERSION = 1

CSV_COLUMNS: tuple[tuple[str, str], ...] = (
    ("run_id", "id da medição"),
    ("scenario_id", "id do cenário"),
    ("scenario", "cenário"),
    ("started_at", "início (UTC)"),
    ("local_time", "início (hora local)"),
    ("local_tz", "fuso"),
    ("room", "cômodo"),
    ("spot_x_m", "posição na planta, x (m)"),
    ("spot_y_m", "posição na planta, y (m)"),
    ("floor", "andar na planta"),
    ("profile", "perfil"),
    ("status", "estado"),
    ("method_version", "versão da metodologia"),
    ("ignored", "desconsiderada"),
    ("computer", "computador"),
    ("cpu", "processador"),
    ("system", "sistema"),
    ("adapter", "placa de rede"),
    ("adapter_driver", "driver da placa"),
    ("router", "roteador"),
    ("iface_kind", "meio"),
    ("link_mbps", "velocidade do cabo (Mbps)"),
    ("wifi_standard", "padrão do Wi-Fi"),
    ("wifi_freq_mhz", "frequência (MHz)"),
    ("wifi_channel", "canal"),
    ("wifi_width_mhz", "largura do canal (MHz)"),
    ("wifi_rssi_dbm", "sinal (dBm)"),
    ("wifi_networks_around", "redes em volta"),
    ("wifi_networks_sharing", "redes no mesmo canal"),
    ("on_battery", "na bateria"),
    ("cpu_load_pct", "uso do processador no teste (%)"),
    ("dns_owner", "DNS em uso"),
    ("isp_name_seen", "operadora vista"),
    ("isp_asn", "ASN"),
    ("download_mbps", "download (Mbps)"),
    ("worst_second_mbps", "pior segundo do download (Mbps)"),
    ("steadiness_pct", "constância do download (%)"),
    ("upload_mbps", "upload (Mbps)"),
    ("latency_ms", "latência (ms)"),
    ("latency_p95_ms", "latência p95 (ms)"),
    ("jitter_ms", "jitter (ms)"),
    ("loss_pct", "perda (%)"),
    ("gateway_ms", "até o roteador (ms)"),
    ("isp_edge_ms", "até a operadora (ms)"),
    ("loaded_download_ms", "latência baixando (ms)"),
    ("loaded_upload_ms", "latência enviando (ms)"),
    ("bufferbloat_ms", "bufferbloat (ms)"),
    ("bufferbloat_grade", "nota de bufferbloat"),
    ("micro_cuts", "microcortes"),
    ("micro_home_cuts", "microcortes do Wi-Fi ou do roteador"),
    ("micro_longest_ms", "maior microcorte (ms)"),
    ("micro_s", "tempo procurando microcortes (s)"),
    ("wifi_rate_mbps", "velocidade do rádio no download (Mbps)"),
    ("wifi_noise_dbm", "ruído do Wi-Fi (dBm)"),
    ("wifi_busy_pct", "canal ocupado (%)"),
    ("wifi_retry_pct", "reenvios do Wi-Fi (%)"),
    ("services_ms", "serviços (ms)"),
    ("dns_system_ms", "DNS do sistema (ms)"),
    ("dns_public_ms", "DNS público (ms)"),
    ("dns_system_new_ms", "DNS do sistema, sites menos visitados (ms)"),
    ("dns_system_new_loss_pct", "DNS do sistema, sem resposta (%)"),
    ("dns_public_new_ms", "DNS público, sites menos visitados (ms)"),
    ("dns_public_new_loss_pct", "DNS público, sem resposta (%)"),
    ("games_ms", "jogos em SP (ms)"),
    ("international_ms", "EUA (ms)"),
    ("outages", "quedas"),
    ("outage_s", "tempo em queda (s)"),
    ("tags", "etiquetas"),
    ("flags", "marcas"),
    ("title", "título"),
    ("notes", "anotações"),
)


class CsvStyle(StrEnum):
    EXCEL_BR = "excel-br"
    INTERNATIONAL = "international"


def _row(bundle: RunBundle, scenario: Scenario, metrics: RunMetrics) -> dict[str, Any]:
    run, computer = bundle.run, bundle.computer

    def seen(block: str, name: str) -> Any:
        found = run.context.get(block)
        return found.get(name) if isinstance(found, dict) else None

    return {
        "run_id": run.id,
        "scenario_id": scenario.id,
        "scenario": scenario.title,
        "started_at": run.started_at,
        "local_time": metrics.local_time.strftime("%Y-%m-%d %H:%M:%S"),
        "local_tz": run.local_tz,
        "room": run.room,
        "spot_x_m": run.spot[0] if run.spot else None,
        "spot_y_m": run.spot[1] if run.spot else None,
        "floor": run.floor,
        "profile": str(run.profile),
        "status": str(run.status),
        "method_version": run.method_version,
        "ignored": run.ignored,
        "computer": None if computer is None else computer_name(computer),
        "cpu": None if computer is None else computer.cpu,
        "system": seen("computer", "system") or run.os,
        "adapter": run.adapter_name,
        "adapter_driver": seen("adapter", "driver"),
        "router": run.router_name,
        "iface_kind": None if run.iface_kind is None else str(run.iface_kind),
        "link_mbps": run.link_mbps,
        "wifi_channel": run.wifi_channel,
        "wifi_width_mhz": run.wifi_width_mhz,
        "wifi_networks_around": seen("around", "networks"),
        "wifi_networks_sharing": seen("around", "overlapping"),
        "on_battery": seen("netinfo", "on_battery"),
        "cpu_load_pct": seen("computer", "cpu_load_pct"),
        "dns_owner": run.context.get("dns"),
        "wifi_standard": None if run.wifi_standard is None else str(run.wifi_standard),
        "wifi_freq_mhz": run.wifi_freq_mhz,
        "wifi_rssi_dbm": signal_of(run),
        "isp_name_seen": run.isp_name_seen,
        "isp_asn": run.isp_asn,
        **{name: getattr(metrics, name) for name, _ in CSV_COLUMNS if hasattr(metrics, name)},
        "services_ms": "; ".join(
            f"{name} {'-' if ms is None else round(ms, 1)}" for name, ms in metrics.services
        ),
        "tags": "; ".join(run.tags),
        "flags": " ".join(run.flags),
        "title": run.title,
        "notes": run.notes,
    }


def cell(value: Any, style: CsvStyle) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        text = repr(round(value, 6))
        return text.replace(".", ",") if style is CsvStyle.EXCEL_BR else text
    return str(value)


def write_csv(
    out: TextIO,
    rows: Iterable[tuple[RunBundle, Scenario]],
    *,
    style: CsvStyle = CsvStyle.EXCEL_BR,
) -> int:
    """Write the runs; returns how many. The header has the Portuguese names in the Brazilian
    style and the field names in the international one."""
    brazilian = style is CsvStyle.EXCEL_BR
    writer = csv.writer(out, delimiter=";" if brazilian else ",", lineterminator="\r\n")
    writer.writerow([label if brazilian else name for name, label in CSV_COLUMNS])
    count = 0
    for bundle, scenario in rows:
        data = _row(bundle, scenario, run_metrics(bundle))
        writer.writerow([cell(data.get(name), style) for name, _ in CSV_COLUMNS])
        count += 1
    return count


def write_samples_csv(
    out: TextIO, bundles: Iterable[RunBundle], *, style: CsvStyle = CsvStyle.EXCEL_BR
) -> int:
    """Every probe: one row per probe, ``rtt_ms`` empty when there was no reply."""
    brazilian = style is CsvStyle.EXCEL_BR
    writer = csv.writer(out, delimiter=";" if brazilian else ",", lineterminator="\r\n")
    writer.writerow(
        ["run_id", "target_id", "probe", "ip_version", "phase", "seq", "t_ms", "rtt_ms"]
    )
    count = 0
    for bundle in bundles:
        for series in bundle.latency:
            for seq, (t_ms, rtt_us) in enumerate(series.samples):
                rtt = None if rtt_us is None else rtt_us / 1000
                writer.writerow(
                    [
                        bundle.run.id, series.target_id, str(series.probe), series.ip_version,
                        str(series.phase), seq, t_ms, cell(rtt, style),
                    ]
                )  # fmt: skip
                count += 1
    return count


def _plain(value: Any) -> Any:
    if isinstance(value, StrEnum):
        return str(value)
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _as_dict(value)
    return value


def _as_dict(obj: Any, *, drop: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        f.name: _plain(getattr(obj, f.name)) for f in dataclasses.fields(obj) if f.name not in drop
    }


def run_document(
    bundle: RunBundle,
    scenario: Scenario,
    *,
    samples: bool = False,
    options: ExportOptions | None = None,
) -> dict[str, Any]:
    """One run as a JSON document, in the shape of ``run.v1.schema.json``."""
    bundle = anonymize(bundle, options or ExportOptions())
    run = bundle.run
    metrics = run_metrics(bundle)
    observed = {
        "iface_kind": _plain(run.iface_kind),
        "link_mbps": run.link_mbps,
        "wifi_standard": _plain(run.wifi_standard),
        "wifi_freq_mhz": run.wifi_freq_mhz,
        "wifi_channel": run.wifi_channel,
        "wifi_width_mhz": run.wifi_width_mhz,
        "wifi_rssi_dbm": run.wifi_rssi_dbm,
        "wifi_tx_mbps": run.wifi_tx_mbps,
        "wifi_rx_mbps": run.wifi_rx_mbps,
        "isp_asn": run.isp_asn,
        "isp_name_seen": run.isp_name_seen,
        "background_mbps": run.background_mbps,
        "adapter_key": run.adapter_key,
        "adapter_name": run.adapter_name,
        "router_name": run.router_name,
    }
    # Who served the speed test is in each test of "throughput".
    known = ("run_id", "scenario_id", "started_at", "local_time", "speed_provider")
    metric_values = _as_dict(metrics, drop=known)
    metric_values["local_time"] = metrics.local_time.isoformat()
    document = {
        "format_version": JSON_FORMAT_VERSION,
        "run": {
            "id": run.id,
            "scenario": _as_dict(scenario, drop=("archived", "plan_id", *DECIDING)),
            "campaign_id": run.campaign_id,
            "title": run.title,
            "notes": run.notes,
            "profile": str(run.profile),
            "trigger": str(run.trigger),
            "status": str(run.status),
            "started_at": run.started_at,
            "ended_at": run.ended_at,
            "local_tz": run.local_tz,
            "app_version": run.app_version,
            "method_version": run.method_version,
            "os": run.os,
            "room": run.room,
            "spot": None if run.spot is None else list(run.spot),
            "floor": run.floor,
            "ignored": run.ignored,
            "tags": list(run.tags),
            "starred": run.starred,
            "computer": None if bundle.computer is None else _as_dict(bundle.computer),
            "observed": observed,
            "throughput": [
                _as_dict(t, drop=() if samples else ("samples",)) for t in bundle.throughput
            ],
            "latency": [_as_dict(s, drop=() if samples else ("samples",)) for s in bundle.latency],
            "routes": [_as_dict(r) for r in bundle.routes],
            "events": [_as_dict(e) for e in bundle.events],
            "flags": list(run.flags),
            "context": dict(run.context),
            "metrics": metric_values,
        },
    }
    return document


def iter_json_lines(
    rows: Iterable[tuple[RunBundle, Scenario]],
    *,
    samples: bool = False,
    options: ExportOptions | None = None,
) -> Iterator[str]:
    for bundle, scenario in rows:
        document = run_document(bundle, scenario, samples=samples, options=options)
        yield json.dumps(document, ensure_ascii=False, sort_keys=True)


def schema_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "run.v1.schema.json"
