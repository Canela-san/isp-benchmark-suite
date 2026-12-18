"""``ispbench history``, ``show``, ``export`` and ``import``."""

from __future__ import annotations

import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from ispbench import config as config_module
from ispbench import targets, textfmt
from ispbench.analysis.metrics import run_metrics
from ispbench.cli.base import CliError, DbOption, app, console, write_json
from ispbench.cli.measure import PROFILE_LABELS, STATUS_LABELS, metrics_dict, print_summary
from ispbench.cli.scenarios import resolve_scenario
from ispbench.domain import Profile, RunBundle, Scenario
from ispbench.domain import flags as run_flags
from ispbench.labels import describe
from ispbench.storage import Database

STATUS_SHORT = {
    "ok": "[green]ok[/]",
    "partial": "[yellow]parcial[/]",
    "failed": "[red]falhou[/]",
    "cancelled": "[yellow]interrompida[/]",
}


def _profile_label(profile: Profile) -> str:
    return PROFILE_LABELS.get(profile, "Antiga" if profile is Profile.LEGACY else str(profile))


@app.command()
def history(
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Só deste cenário (ID ou título).")
    ] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Quantas mostrar.", min=1)] = 20,
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Lista as últimas medições com os números principais."""
    with Database.open(db_path) as db:
        chosen = resolve_scenario(db, scenario) if scenario else None
        runs = db.runs.select(scenario_id=chosen.id if chosen else None, limit=limit)
        titles = {s.id: s.title for s in db.scenarios.list(include_archived=True)}
        metrics = [run_metrics(b) for b in db.runs.bundles([r.id for r in runs])]
    if as_json:
        write_json([{**metrics_dict(m), "scenario": titles.get(m.scenario_id)} for m in metrics])
        return
    if not metrics:
        console.print("Nenhuma medição ainda. Meça agora com: ispbench run")
        return
    table = Table()
    table.add_column("Quando")
    if chosen is None:
        table.add_column("Cenário", max_width=28, overflow="ellipsis", no_wrap=True)
    table.add_column("Perfil")
    table.add_column("Download", justify="right")
    table.add_column("Upload", justify="right")
    table.add_column("Latência", justify="right")
    table.add_column("Jitter", justify="right")
    table.add_column("Perda", justify="right")
    table.add_column("Estado")
    table.add_column("ID", style="dim")
    by_id = {r.id: r for r in runs}
    for m in metrics:
        run = by_id[m.run_id]
        cells = [textfmt.when(m.local_time, year=True)]
        if chosen is None:
            cells.append(titles.get(m.scenario_id, "?"))
        cells += [
            _profile_label(run.profile),
            textfmt.mbps(m.download_mbps),
            textfmt.mbps(m.upload_mbps),
            textfmt.ms(m.latency_ms),
            textfmt.ms(m.jitter_ms),
            textfmt.pct(m.loss_pct),
            STATUS_SHORT.get(str(run.status), str(run.status)),
            textfmt.short_id(run.id),
        ]
        table.add_row(*cells)
    console.print(table)


def _find_run(db: Database, query: str) -> RunBundle:
    compact = query.replace("-", "").lower()
    candidates = db.runs.find(query)
    if not candidates:
        candidates = [r for r in db.runs.select() if r.id.replace("-", "").endswith(compact)]
    if not candidates:
        raise CliError(f"nenhuma medição com o ID “{query}”. Veja: ispbench history")
    if len(candidates) > 1:
        raise CliError(f"mais de uma medição começa com “{query}”; use mais caracteres")
    bundle = db.runs.bundle(candidates[0].id, samples=False)
    assert bundle is not None  # noqa: S101 - it was just found
    return bundle


@app.command()
def show(
    run_id: Annotated[str, typer.Argument(help="ID da medição (os 8 últimos caracteres bastam).")],
    as_json: Annotated[
        bool, typer.Option("--json", help="Saída em JSON (formato de exportação).")
    ] = False,
    db_path: DbOption = None,
) -> None:
    """Mostra uma medição em detalhe."""
    from ispbench.exchange.tables import run_document

    with Database.open(db_path) as db:
        bundle = _find_run(db, run_id)
        scenario = db.scenarios.get(bundle.run.scenario_id)
    assert scenario is not None  # noqa: S101 - foreign key
    if as_json:
        write_json(run_document(bundle, scenario))
        return
    run = bundle.run
    metrics = run_metrics(bundle)
    console.print(f"[bold]{scenario.title}[/] · {describe(scenario)}", highlight=False)
    head = f"{textfmt.when(metrics.local_time, year=True)} · perfil {_profile_label(run.profile)}"
    if run.title:
        head += f" · {run.title}"
    console.print(head, highlight=False)
    if run.notes:
        console.print(run.notes, style="dim")
    duration = 0.0
    if run.ended_at:
        from ispbench.domain.clock import parse_utc

        duration = (parse_utc(run.ended_at) - parse_utc(run.started_at)).total_seconds()
    print_summary(bundle, metrics, duration)
    if metrics.approximate:
        console.print("[dim]Medição da ferramenta antiga: a latência é a média, não a mediana.[/]")
    table = Table(title="Latência por destino", title_justify="left")
    table.add_column("Destino")
    table.add_column("Sonda")
    table.add_column("Fase")
    table.add_column("Mediana", justify="right")
    table.add_column("p95", justify="right")
    table.add_column("Jitter", justify="right")
    table.add_column("Perda", justify="right")
    for s in bundle.latency:
        name = targets.label(s.target_id) + (" (IPv6)" if s.ip_version == 6 else "")
        loss = textfmt.pct(s.loss_pct)
        if s.flags:
            loss += " [yellow]*[/]"
        table.add_row(
            name,
            str(s.probe).upper(),
            str(s.phase),
            textfmt.ms(s.rtt_p50_ms if s.rtt_p50_ms is not None else s.rtt_mean_ms),
            textfmt.ms(s.rtt_p95_ms),
            textfmt.ms(s.jitter_ms),
            loss,
        )
    console.print(table)
    flagged = sorted({f for s in bundle.latency for f in s.flags})
    for flag in flagged:
        console.print(f"[yellow]*[/] {run_flags.describe(flag)}")
    for test in bundle.throughput:
        server = test.server_name or test.provider
        if str(test.status) == "ok":
            console.print(
                f"{test.direction.capitalize()}: mediana {textfmt.mbps(test.mbps_p50)}, "
                f"p90 {textfmt.mbps(test.mbps_p90)}, {test.streams or '?'} conexões, {server}",
                highlight=False,
            )
        else:
            console.print(f"{test.direction.capitalize()}: [red]falhou[/] ({test.error})")
    path = run.context.get("path", {})
    if path.get("read"):
        notes = []
        if path.get("cgnat"):
            notes.append("CGNAT: o IP público é compartilhado com outros clientes")
        if path.get("double_nat") in ("likely", "possible"):
            word = "provável" if path["double_nat"] == "likely" else "possível"
            notes.append(f"NAT duplo {word}: dois roteadores em sequência")
        ipv6 = run.context.get("ipv6", {})
        if ipv6.get("works"):
            notes.append("IPv6 funcionando")
        elif ipv6.get("route"):
            notes.append("IPv6 configurado, mas sem resposta")
        if notes:
            console.print("Conexão por dentro: " + "; ".join(notes) + ".", highlight=False)
    console.print(f"ID {run.id}", style="dim")


class ExportFormat(StrEnum):
    ISPBENCH = "ispbench"
    CSV = "csv"
    JSON = "json"


class CsvFlavor(StrEnum):
    EXCEL_BR = "excel-br"
    INTERNATIONAL = "international"


def _selected(db: Database, scenarios: list[str] | None) -> list[Scenario]:
    if not scenarios:
        return db.scenarios.list(include_archived=True)
    return [resolve_scenario(db, query) for query in scenarios]


@app.command("export")
def export(
    output: Annotated[Path, typer.Argument(help="Arquivo a criar (- para a saída padrão).")],
    fmt: Annotated[
        ExportFormat | None,
        typer.Option("--format", "-f", help="ispbench, csv ou json (padrão: pela extensão)."),
    ] = None,
    scenario: Annotated[
        list[str] | None, typer.Option("--scenario", "-s", help="Só estes cenários (pode repetir).")
    ] = None,
    csv_flavor: Annotated[
        CsvFlavor, typer.Option("--csv", help="excel-br (; e vírgula decimal) ou international.")
    ] = CsvFlavor.EXCEL_BR,
    samples: Annotated[
        bool, typer.Option("--samples", help="CSV: cada sonda; JSON: inclui as sondas.")
    ] = False,
    no_notes: Annotated[
        bool, typer.Option("--no-notes", help="Sem títulos e anotações das medições.")
    ] = False,
    full_routes: Annotated[
        bool,
        typer.Option("--full-routes", help="Mantém os primeiros saltos públicos das rotas."),
    ] = False,
    db_path: DbOption = None,
) -> None:
    """Exporta medições: .ispbench (backup e troca), CSV (planilhas) ou JSON (programas).

    Nenhum formato leva o nome da rede Wi-Fi (SSID), o BSSID ou o seu IP.
    """
    from ispbench.exchange.ispbench_file import ExportOptions, export_file
    from ispbench.exchange.tables import CsvStyle, iter_json_lines, write_csv, write_samples_csv

    chosen_format = fmt or _format_from_suffix(output)
    settings = config_module.load()
    options = ExportOptions(
        trim_route_hops=0 if full_routes else settings.trim_route_hops,
        include_notes=not no_notes,
    )
    with Database.open(db_path) as db:
        selected = _selected(db, scenario)
        if chosen_format is ExportFormat.ISPBENCH:
            if str(output) == "-":
                raise CliError("o .ispbench precisa de um arquivo, não da saída padrão")
            report = export_file(
                db,
                output,
                ExportOptions(
                    scenario_ids=tuple(s.id for s in selected),
                    trim_route_hops=options.trim_route_hops,
                    include_notes=options.include_notes,
                ),
            )
            console.print(f"{report.runs} medições de {report.scenarios} cenários em {report.path}")
            return
        rows = [
            (bundle, s)
            for s in selected
            for bundle in db.runs.bundles(
                [r.id for r in db.runs.select(scenario_id=s.id, newest_first=False)],
                samples=samples,
            )
        ]
    style = CsvStyle(csv_flavor.value)
    to_stdout = str(output) == "-"
    encoding = (
        "utf-8-sig" if style is CsvStyle.EXCEL_BR and chosen_format is ExportFormat.CSV else "utf-8"
    )
    handle = sys.stdout if to_stdout else output.open("w", encoding=encoding, newline="")
    try:
        if chosen_format is ExportFormat.CSV:
            if samples:
                count = write_samples_csv(handle, (b for b, _ in rows), style=style)
                what = "sondas"
            else:
                count = write_csv(handle, rows, style=style)
                what = "medições"
        else:
            count = 0
            for line in iter_json_lines(rows, samples=samples, options=options):
                handle.write(line + "\n")
                count += 1
            what = "medições"
    finally:
        if not to_stdout:
            handle.close()
    if not to_stdout:
        console.print(f"{count} {what} em {output}")


def _format_from_suffix(path: Path) -> ExportFormat:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return ExportFormat.CSV
    if suffix in (".json", ".jsonl"):
        return ExportFormat.JSON
    if suffix == ".ispbench":
        return ExportFormat.ISPBENCH
    raise CliError("diga o formato com --format (ispbench, csv ou json)")


@app.command("import")
def import_(
    file: Annotated[
        Path, typer.Argument(help="Arquivo .ispbench.", exists=True, dir_okay=False, readable=True)
    ],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Mostra o que seria importado, sem gravar.")
    ] = False,
    db_path: DbOption = None,
) -> None:
    """Importa um arquivo .ispbench (seu backup ou de outra pessoa).

    O arquivo é conferido antes: um .ispbench modificado ou de outro programa é recusado.
    Importar de novo não duplica nada.
    """
    from ispbench.exchange.ispbench_file import InvalidExportError, import_file

    with Database.open(db_path) as db:
        try:
            report = import_file(db, file, dry_run=dry_run)
        except InvalidExportError as exc:
            raise CliError(f"arquivo recusado: {exc}") from exc
    prefix = "Simulação, nada foi gravado. " if dry_run else ""
    verb = "seriam importadas" if dry_run else "importadas"
    console.print(
        f"{prefix}{report.runs_added} medições {verb}"
        + (f" ({report.runs_existing} já existiam)" if report.runs_existing else "")
        + "."
    )
    for title in report.scenarios_added:
        console.print(f"  [green]+[/] {title}")
    for title in report.scenarios_existing:
        console.print(f"  [dim]= {title} (já existia)[/]")


__all__ = ["STATUS_LABELS"]
