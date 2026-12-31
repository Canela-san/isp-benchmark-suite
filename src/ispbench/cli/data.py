"""``ispbench history``, ``show``, ``delete``, ``move``, ``export``, ``import`` and the like."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from ispbench import config as config_module
from ispbench import targets, textfmt
from ispbench.analysis.metrics import RunMetrics, run_metrics
from ispbench.cli.base import CliError, DbOption, app, console, trash_app, write_json
from ispbench.cli.measure import PROFILE_LABELS, STATUS_LABELS, metrics_dict, print_summary
from ispbench.cli.scenarios import resolve_scenario
from ispbench.domain import Profile, Run, RunBundle, Scenario
from ispbench.domain import flags as run_flags
from ispbench.domain.clock import parse_utc
from ispbench.environment import (
    GROUP_TITLES,
    Fact,
    Scene,
    Trait,
    computer_name,
    connection_of,
    medium_named,
    scene,
)
from ispbench.i18n import N_, tr, trn
from ispbench.labels import describe
from ispbench.measured import with_numbers
from ispbench.services import empty_old_trash, move_runs, scenes
from ispbench.storage import Database

STATUS_SHORT = {
    "ok": N_("[green]ok[/]"),
    "partial": N_("[yellow]parcial[/]"),
    "failed": N_("[red]falhou[/]"),
    "cancelled": N_("[yellow]interrompida[/]"),
}


def _profile_label(profile: Profile) -> str:
    return tr(
        PROFILE_LABELS.get(profile) or (N_("Antiga") if profile is Profile.LEGACY else profile)
    )


@app.command()
def history(
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Só deste cenário (ID ou título).")
    ] = None,
    computer: Annotated[
        str | None, typer.Option("--computer", help="Só deste computador (parte do nome).")
    ] = None,
    adapter: Annotated[
        str | None, typer.Option("--adapter", help="Só com esta placa de rede (parte do nome).")
    ] = None,
    network: Annotated[
        str | None, typer.Option("--network", help="Só nesta rede Wi-Fi ou roteador.")
    ] = None,
    room: Annotated[
        str | None, typer.Option("--room", help="Só neste cômodo (parte do nome).")
    ] = None,
    connection: Annotated[
        str | None,
        typer.Option("--connection", "-c", help='Só por esta conexão: "cabo", "wifi", "Wi-Fi 6".'),
    ] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Quantas mostrar.", min=1)] = 20,
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Lista as últimas medições com os números principais."""
    wanted = {
        Trait.COMPUTER: computer,
        Trait.ADAPTER: adapter,
        Trait.NETWORK: network,
        Trait.ROOM: room,
    }
    medium = medium_named(connection) if connection else None
    if medium is None:
        wanted[Trait.CONNECTION] = connection
    with Database.open(db_path) as db:
        chosen = resolve_scenario(db, scenario) if scenario else None
        runs = db.runs.select(scenario_id=chosen.id if chosen else None, medium=medium)
        if any(wanted.values()):
            where = scenes(db, runs)
            runs = [r for r in runs if _matches(where, r, wanted)]
        runs = runs[:limit]
        titles = {s.id: s.title for s in db.scenarios.list(include_archived=True)}
        metrics = [m.metrics for m in with_numbers(db, runs)]
    if as_json:
        write_json([{**metrics_dict(m), "scenario": titles.get(m.scenario_id)} for m in metrics])
        return
    if not metrics:
        console.print(tr("Nenhuma medição ainda. Meça agora com: ispbench run"))
        return
    by_id = {r.id: r for r in runs}
    rows = [_history_row(m, by_id[m.run_id], titles) for m in metrics]
    hidden = {"Cenário"} if chosen else set()
    for name in ("Conexão", "Cômodo"):
        if len({str(row[name]) for row in rows}) < 2:
            hidden.add(name)  # every one the same: it says nothing
    console.print(_history_table(rows, hidden=hidden))


LEAST_WANTED = ("Jitter", "Perfil", "Perda", "Upload", "Latência", "Cômodo", "Conexão")
"""What leaves the history first in a narrow terminal. The ID never does: it is what ``show``,
``delete`` and ``move`` ask for."""
SCENARIO_WIDTH = (12, 28)
NUMBERS = ("Download", "Upload", "Latência", "Jitter", "Perda")


def _history_row(m: RunMetrics, run: Run, titles: Mapping[str, str]) -> dict[str, Text]:
    status = str(run.status)
    state = tr("[dim]desconsiderada[/]" if run.ignored else STATUS_SHORT.get(status, status))
    this_year = datetime.now().astimezone().year
    return {
        "Quando": Text(textfmt.when(m.local_time, year=m.local_time.year != this_year)),
        "Cenário": Text(titles.get(m.scenario_id, "?")),
        "Cômodo": Text(run.room or "—"),
        "Conexão": Text(kind.short if (kind := connection_of(run)) else "—"),
        "Perfil": Text(_profile_label(run.profile)),
        "Download": Text(textfmt.mbps(m.download_mbps)),
        "Upload": Text(textfmt.mbps(m.upload_mbps)),
        "Latência": Text(textfmt.ms(m.latency_ms)),
        "Jitter": Text(textfmt.ms(m.jitter_ms)),
        "Perda": Text(textfmt.pct(m.loss_pct)),
        N_("Estado"): Text.from_markup(state),
        "ID": Text(textfmt.short_id(run.id), style="dim"),
    }


def _history_table(rows: list[dict[str, Text]], hidden: set[str]) -> Table:
    """As many columns as fit, whole: a number cut in half is worse than one left out."""
    least, most = SCENARIO_WIDTH
    widths = {name: max(len(tr(name)), *(r[name].cell_len for r in rows)) for name in rows[0]}
    for name in ("", *LEAST_WANTED):
        hidden = {*hidden, name}
        shown = [n for n in widths if n not in hidden]
        room = console.width - 4 - sum(widths[n] + 3 for n in shown if n != "Cenário")
        needed = min(least, widths["Cenário"]) if "Cenário" in shown else -3
        if room >= needed:
            break
    table = Table()
    for name in shown:
        table.add_column(
            tr(name),
            justify="right" if name in NUMBERS else "left",
            max_width=max(least, min(most, room)) if name == "Cenário" else None,
            overflow="ellipsis",
            no_wrap=True,
        )
    for row in rows:
        table.add_row(*(row[name] for name in shown))
    return table


def _matches(where: Scene, run: Run, wanted: Mapping[Trait, str | None]) -> bool:
    for trait, text in wanted.items():
        if text is None:
            continue
        found = where.of(run, trait)
        if found is None or text.casefold() not in found[1].casefold():
            return False
    return True


def _find_run(db: Database, query: str) -> RunBundle:
    compact = query.replace("-", "").lower()
    candidates = db.runs.find(query)
    if not candidates:
        candidates = [r for r in db.runs.select() if r.id.replace("-", "").endswith(compact)]
    if not candidates:
        raise CliError(
            tr("nenhuma medição com o ID “{query}”. Veja: ispbench history").format(query=query)
        )
    if len(candidates) > 1:
        raise CliError(
            tr("mais de uma medição começa com “{query}”; use mais caracteres").format(query=query)
        )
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
        duration = (parse_utc(run.ended_at) - parse_utc(run.started_at)).total_seconds()
    print_summary(bundle, metrics, duration, scenario)
    if metrics.approximate:
        console.print(
            tr("[dim]Medição da ferramenta antiga: a latência é a média, não a mediana.[/]")
        )
    table = Table(title=tr("Latência por destino"), title_justify="left")
    table.add_column(tr("Destino"))
    table.add_column(tr("Sonda"))
    table.add_column(tr("Fase"))
    table.add_column(tr("Mediana"), justify="right")
    table.add_column("p95", justify="right")
    table.add_column("Jitter", justify="right")
    table.add_column(tr("Perda"), justify="right")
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
                tr("{way}: mediana {mbps}, p90 {mbps_p90}, {streams} conexões, {server}").format(
                    way=test.direction.capitalize(),
                    mbps=textfmt.mbps(test.mbps_p50),
                    mbps_p90=textfmt.mbps(test.mbps_p90),
                    streams=test.streams or "?",
                    server=server,
                ),
                highlight=False,
            )
        else:
            console.print(f"{test.direction.capitalize()}: [red]falhou[/] ({test.error})")
    _print_scene(scene(bundle))  # without the network's name: this output gets pasted around
    path = run.context.get("path", {})
    if path.get("read"):
        notes = []
        if path.get("cgnat"):
            notes.append(tr("CGNAT: o IP público é compartilhado com outros clientes"))
        if path.get("double_nat") in ("likely", "possible"):
            word = tr("provável") if path["double_nat"] == "likely" else tr("possível")
            notes.append(tr("NAT duplo {word}: dois roteadores em sequência").format(word=word))
        if notes:
            console.print(tr("Conexão por dentro: ") + "; ".join(notes) + ".", highlight=False)
    console.print(f"ID {run.id}", style="dim")


def _mid(name: str) -> str:
    """``name`` inside a sentence: ``Processador`` gets a small letter, ``MTU`` does not."""
    return name if name[1:2].isupper() else name[:1].lower() + name[1:]


def _print_scene(facts: list[Fact]) -> None:
    """The computer, the card and the network the run was measured with."""
    for group, title in ((g, tr(t)) for g, t in GROUP_TITLES.items()):
        items = [f"{_mid(f.label)} {f.text}" for f in facts if f.group is group and f.listed]
        if items:
            console.print(f"[bold]{title}:[/] {escape('; '.join(items))}", highlight=False)


# --- setting aside, moving and deleting ----------------------------------------------------------

RunIds = Annotated[
    list[str], typer.Argument(help="IDs das medições (os 8 últimos caracteres bastam).")
]


def find_runs(db: Database, queries: list[str]) -> list[str]:
    return list(dict.fromkeys(_find_run(db, q).run.id for q in queries))


@app.command()
def delete(run_ids: RunIds, db_path: DbOption = None) -> None:
    """Apaga medições. Elas ficam 30 dias na lixeira: ispbench trash."""
    with Database.open(db_path) as db:
        empty_old_trash(db)
        n = db.runs.discard(find_runs(db, run_ids))
    console.print(
        trn("{n} medição foi para a lixeira.", "{n} medições foram para a lixeira.", n).format(n=n)
    )
    console.print(tr("Para trazer de volta: ispbench trash restore"), style="dim")


@app.command()
def ignore(
    run_ids: RunIds,
    undo: Annotated[bool, typer.Option("--undo", help="Volta a considerar.")] = False,
    db_path: DbOption = None,
) -> None:
    """Desconsidera medições: continuam no histórico, mas saem das médias e comparações."""
    with Database.open(db_path) as db:
        n = db.runs.set_ignored(find_runs(db, run_ids), not undo)
    text = (
        trn("{n} medição voltou a contar.", "{n} medições voltaram a contar.", n)
        if undo
        else trn("{n} medição não conta mais.", "{n} medições não contam mais.", n)
    )
    console.print(text.format(n=n))


@app.command()
def move(
    run_ids: RunIds,
    to: Annotated[str, typer.Option("--to", "-t", help="Cenário de destino (ID ou título).")],
    db_path: DbOption = None,
) -> None:
    """Passa medições para outro cenário."""
    with Database.open(db_path) as db:
        target = resolve_scenario(db, to)
        n = move_runs(db, find_runs(db, run_ids), target)
    console.print(
        trn(
            "{n} medição passou para “{title}”.", "{n} medições passaram para “{title}”.", n
        ).format(n=n, title=target.title)
    )


@trash_app.callback()
def trash_list(context: typer.Context, db_path: DbOption = None) -> None:
    """Lista o que está na lixeira."""
    if context.invoked_subcommand is not None:
        return
    with Database.open(db_path) as db:
        items = db.runs.trash()
        titles = {s.id: s.title for s in db.scenarios.list(include_archived=True)}
    if not items:
        console.print(tr("A lixeira está vazia."))
        return
    table = Table()
    for name in (tr("Medida em"), tr("Cenário"), tr("Apagada em"), "ID"):
        table.add_column(name)
    for run, since in items:
        table.add_row(
            textfmt.when(parse_utc(run.started_at).astimezone(), year=True),
            titles.get(run.scenario_id, "?"),
            textfmt.when(parse_utc(since).astimezone(), year=True),
            textfmt.short_id(run.id),
        )
    console.print(table)


def _trashed(db: Database, queries: list[str]) -> list[str]:
    ids = [run.id for run, _ in db.runs.trash()]
    found = []
    for query in queries:
        compact = query.replace("-", "").lower()
        matches = [i for i in ids if i.startswith(query) or i.replace("-", "").endswith(compact)]
        if len(matches) != 1:
            what = tr("nenhuma medição") if not matches else tr("mais de uma medição")
            raise CliError(
                tr("{what} na lixeira com o ID “{query}”. Veja: ispbench trash").format(
                    what=what, query=query
                )
            )
        found += matches
    return found


@trash_app.command("restore")
def trash_restore(
    run_ids: Annotated[
        list[str] | None, typer.Argument(help="IDs das medições (sem nenhum: todas).")
    ] = None,
    db_path: DbOption = None,
) -> None:
    """Traz medições de volta da lixeira."""
    with Database.open(db_path) as db:
        ids = _trashed(db, run_ids) if run_ids else [run.id for run, _ in db.runs.trash()]
        n = db.runs.restore(ids)
    console.print(
        trn("{n} medição voltou ao histórico.", "{n} medições voltaram ao histórico.", n).format(
            n=n
        )
    )


@trash_app.command("empty")
def trash_empty(
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Não pergunta.")] = False,
    db_path: DbOption = None,
) -> None:
    """Apaga de vez o que está na lixeira."""
    with Database.open(db_path) as db:
        n = db.runs.trash_count()
        if n and not yes:
            question = tr("Apagar de vez {runs}? Não dá para desfazer.").format(
                runs=textfmt.runs(n)
            )
            typer.confirm(question, abort=True)
        db.runs.purge()
    console.print(
        trn("{n} medição apagada de vez.", "{n} medições apagadas de vez.", n).format(n=n)
    )


@app.command()
def computer(
    name: Annotated[
        str | None, typer.Option("--name", help="Como você quer chamar este computador.")
    ] = None,
    db_path: DbOption = None,
) -> None:
    """Mostra o que o app guarda sobre este computador em cada medição, e dá um nome a ele."""
    from ispbench import netinfo
    from ispbench.netinfo.hardware import read_computer

    found, _ = read_computer()
    if name is not None:
        with Database.open(db_path) as db:
            db.computers.save(found)
            db.computers.rename(found.id, name)
    with Database.open(db_path) as db:
        known = db.computers.get(found.id) or found
    card = netinfo.collect().adapter
    parts = [
        (tr("Nome"), computer_name(known)),
        (tr("Processador"), found.cpu),
        (tr("Memória"), f"{found.memory_gb} GB"),
        (tr("Sistema"), found.system),
        (tr("Placa de rede"), card.name if card else None),
        ("Driver", card.driver if card else None),
    ]
    for label, value in parts:
        if value:
            console.print(f"[bold]{label}:[/] {escape(str(value))}", highlight=False)
    console.print(tr("Número de série, MAC e nome na rede nunca são guardados."), style="dim")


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
        bool,
        typer.Option("--no-notes", help="Sem títulos, anotações, cômodos nem a planta."),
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
                raise CliError(tr("o .ispbench precisa de um arquivo, não da saída padrão"))
            report = export_file(
                db,
                output,
                ExportOptions(
                    scenario_ids=tuple(s.id for s in selected),
                    trim_route_hops=options.trim_route_hops,
                    include_notes=options.include_notes,
                ),
            )
            console.print(
                tr("{runs} medições de {scenarios} cenários em {path}").format(
                    runs=report.runs, scenarios=report.scenarios, path=report.path
                )
            )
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
                what = tr("sondas")
            else:
                count = write_csv(handle, rows, style=style)
                what = tr("medições")
        else:
            count = 0
            for line in iter_json_lines(rows, samples=samples, options=options):
                handle.write(line + "\n")
                count += 1
            what = tr("medições")
    finally:
        if not to_stdout:
            handle.close()
    if not to_stdout:
        console.print(
            tr("{count} {what} em {output}").format(count=count, what=what, output=output)
        )


def _format_from_suffix(path: Path) -> ExportFormat:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return ExportFormat.CSV
    if suffix in (".json", ".jsonl"):
        return ExportFormat.JSON
    if suffix == ".ispbench":
        return ExportFormat.ISPBENCH
    raise CliError(tr("diga o formato com --format (ispbench, csv ou json)"))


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
            raise CliError(tr("arquivo recusado: {exc}").format(exc=exc)) from exc
    text = (
        tr("Simulação, nada foi gravado. {n} medições seriam importadas")
        if dry_run
        else tr("{n} medições importadas")
    )
    console.print(
        text.format(n=report.runs_added)
        + (tr(" ({n} já existiam)").format(n=report.runs_existing) if report.runs_existing else "")
        + "."
    )
    for title in report.scenarios_added:
        console.print(f"  [green]+[/] {title}")
    for title in report.scenarios_existing:
        console.print(tr("  [dim]= {title} (já existia)[/]").format(title=title))


__all__ = ["STATUS_LABELS"]
