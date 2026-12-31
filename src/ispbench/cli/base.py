"""The ``ispbench`` command: the shared pieces and the first commands (doctor, import-legacy).

Messages are in the language of the app. Machine-readable output (``--json``) uses the English
field names of the data format.
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.table import Table
from typer.main import get_command

from ispbench import APP_NAME, __version__
from ispbench.i18n import set_language, system_language, tr

app = typer.Typer(
    name="ispbench",
    help="ISP Bench: mede a qualidade da sua internet e compara conexões.",
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode="rich",
    context_settings={"help_option_names": ["-h", "--help"]},
)
scenario_app = typer.Typer(
    help="Gerencia os cenários (o que está sendo avaliado).", no_args_is_help=True
)
app.add_typer(scenario_app, name="scenario")
campaign_app = typer.Typer(
    help="Campanhas: o computador mede sozinho, em horários marcados.", no_args_is_help=True
)
app.add_typer(campaign_app, name="campaign")
watch_app = typer.Typer(
    help="Vigia de quedas: uma sonda leve o tempo todo, mesmo com o app fechado.",
    no_args_is_help=False,
    invoke_without_command=True,
)
app.add_typer(watch_app, name="watch")
event_app = typer.Typer(
    help="Eventos: o que mudou na casa, para marcar os gráficos.", no_args_is_help=True
)
app.add_typer(event_app, name="event")
trash_app = typer.Typer(
    help="Lixeira: medições apagadas, por 30 dias.",
    no_args_is_help=False,
    invoke_without_command=True,
)
app.add_typer(trash_app, name="trash")
backup_app = typer.Typer(
    help="Cópias de segurança: uma por semana, sozinhas, e a volta a qualquer uma.",
    no_args_is_help=True,
)
app.add_typer(backup_app, name="backup")
room_app = typer.Typer(help="Cômodos: onde da casa a internet é boa.", no_args_is_help=True)
app.add_typer(room_app, name="room")
tool_app = typer.Typer(
    help="Ferramentas avulsas: respondem na hora e não guardam nada.", no_args_is_help=True
)
app.add_typer(tool_app, name="tool")

console = Console()
errors = Console(stderr=True)


class CliError(Exception):
    """A known problem, told in one sentence; ``main`` prints it and exits with ``code``."""

    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


def write_json(data: object) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


_LEVEL_STYLE = {
    "ok": ("✓", "green"),
    "info": ("·", "cyan"),
    "warning": ("!", "yellow"),
    "error": ("✗", "red"),
}

DbOption = Annotated[
    Path | None,
    typer.Option("--db", help="Arquivo do banco (padrão: o banco do usuário).", dir_okay=False),
]


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"{APP_NAME} {__version__}", highlight=False)
        raise typer.Exit


@app.callback()
def _root(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            help="Mostra a versão e sai.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """ISP Bench: mede a qualidade da sua internet ao longo do tempo e compara conexões."""


@app.command()
def doctor(
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Também grava o resultado em JSON neste arquivo."),
    ] = None,
) -> None:
    """Verifica se este computador está pronto para medir."""
    from ispbench.doctor import run_checks

    report = run_checks()
    data = report.as_dict()
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if as_json:
        sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    else:
        console.print(
            tr(
                "[bold]{name} {version}[/] · Python {python} · {system} · instalação: {install}"
            ).format(
                name=APP_NAME,
                version=report.version,
                python=report.python,
                system=report.system,
                install=report.install,
            ),
            highlight=False,
        )
        table = Table(show_header=False, box=None, pad_edge=False)
        for check in report.checks:
            symbol, style = _LEVEL_STYLE[check.level]
            detail = check.detail + (f"\n[dim]{check.hint}[/]" if check.hint else "")
            table.add_row(f"[{style}]{symbol}[/]", f"[bold]{check.title}[/]", detail)
        console.print(table)
    if not report.ok:
        raise typer.Exit(1)


@app.command("import-legacy")
def import_legacy(
    files: Annotated[
        list[Path],
        typer.Argument(
            help="Arquivos Dataset_*.jsonl da ferramenta antiga.",
            exists=True,
            dir_okay=False,
            readable=True,
        ),
    ],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Mostra o que seria importado, sem gravar.")
    ] = False,
    db_path: DbOption = None,
) -> None:
    """Importa as medições da ferramenta antiga (net_analyzer.sh).

    Cada arquivo vira um cenário. Importar de novo só acrescenta as medições novas.
    """
    from ispbench.legacy import import_files
    from ispbench.storage import Database

    with Database.open(db_path) as db:
        if db.migration.backup is not None:
            console.print(
                tr("Backup do banco antes de atualizá-lo: {backup}").format(
                    backup=db.migration.backup
                )
            )
        reports = import_files(files, db, dry_run=dry_run)

    table = Table(title=tr("Simulação: nada foi gravado") if dry_run else None)
    table.add_column(tr("Arquivo"))
    table.add_column(tr("Cenário"))
    table.add_column(tr("Novas"), justify="right")
    table.add_column(tr("Já existiam"), justify="right")
    table.add_column(tr("Linhas com erro"), justify="right")
    for report in reports:
        mark = tr(" [green](novo)[/]") if report.scenario_created else ""
        table.add_row(
            report.path.name,
            report.scenario_title + mark,
            str(report.runs_added),
            str(report.runs_skipped),
            str(len(report.errors)) if report.errors else "",
        )
    console.print(table)
    for report in reports:
        for error in report.errors:
            errors.print(
                tr("[yellow]{file}, linha {n}:[/] {message}").format(
                    file=report.path.name, n=error.line, message=error.message
                )
            )
    added = sum(r.runs_added for r in reports)
    text = tr("{n} medições seriam importadas.") if dry_run else tr("{n} medições importadas.")
    console.print(text.format(n=added))


def _utf8_streams() -> None:
    """Windows pipes default to the ANSI code page, which cannot print ✓ or accented paths."""
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if encoding and encoding != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def _language() -> str:
    """The app's, or the system's when nothing was chosen yet."""
    from ispbench import config

    return config.load().language if config.config_path().exists() else system_language()


def translated(command: Any) -> Any:
    """The help of a command and of all inside it, in the language in use. The texts are written in
    the decorators and docstrings, long before there is a language (scripts/i18n.py reads them)."""
    for thing in (command, *command.params):
        for name in ("help", "short_help"):
            if text := getattr(thing, name, None):
                setattr(thing, name, tr(inspect.cleandoc(text)))
    for inside in getattr(command, "commands", {}).values():
        translated(inside)
    return command


def main(argv: list[str] | None = None) -> int:
    from ispbench.storage import SchemaTooNewError, SQLiteTooOldError

    _utf8_streams()
    set_language(_language())
    try:
        translated(get_command(app))(args=argv, prog_name="ispbench", standalone_mode=True)
    except SystemExit as exit_:
        code = exit_.code
        return code if isinstance(code, int) else (0 if code is None else 1)
    except (SchemaTooNewError, SQLiteTooOldError) as exc:
        # Known situations get a sentence, not a traceback.
        errors.print(tr("[red]Erro:[/] {exc}").format(exc=exc))
        return 2
    except CliError as exc:
        errors.print(tr("[red]Erro:[/] {exc}").format(exc=exc))
        return exc.code
    return 0
