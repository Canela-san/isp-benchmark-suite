"""``ispbench backup``: the copies of the database, and the way back to one."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.table import Table

from ispbench import textfmt
from ispbench.cli.base import CliError, DbOption, backup_app, console, write_json
from ispbench.cli.measure import lock_path
from ispbench.domain.clock import parse_utc
from ispbench.i18n import tr
from ispbench.runner.lock import RunInProgressError, RunLock
from ispbench.storage import Database, copies


@backup_app.command("list")
def backup_list(
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """As cópias que existem e o que cada uma tem. Uma nova é feita sozinha por semana."""
    with Database.open(db_path) as db:
        found = copies.copies(db.copies_folder)
    if as_json:
        write_json(
            [
                {
                    "file": c.path.name,
                    "kind": str(c.kind),
                    "made_at": c.made_at.isoformat(),
                    "scenarios": c.scenarios,
                    "runs": c.runs,
                    "last_run_at": c.last_run_at,
                }
                for c in found
            ]
        )
        return
    if not found:
        console.print("Nenhuma cópia ainda. Faça uma agora com: ispbench backup make")
        return
    table = Table()
    for name in ("Nº", "Feita em", "Motivo", "Cenários", "Medições", "Última medição"):
        table.add_column(name)
    for number, c in enumerate(found, start=1):
        last = textfmt.when(parse_utc(c.last_run_at).astimezone()) if c.last_run_at else "—"
        table.add_row(
            str(number),
            textfmt.when(c.made_at.astimezone(), year=True),
            tr(KIND_TEXT[c.kind]),
            str(c.scenarios),
            str(c.runs),
            last,
        )
    console.print(table)
    console.print("Para voltar a uma: ispbench backup restore Nº")


KIND_TEXT = {
    copies.Kind.AUTO: "semanal",
    copies.Kind.UPDATE: "antes de atualizar o app",
    copies.Kind.UNDO: "antes de voltar a uma cópia",
}


@backup_app.command("make")
def backup_make(db_path: DbOption = None) -> None:
    """Faz uma cópia agora."""
    with Database.open(db_path) as db:
        path = copies.make(db.conn, db.copies_folder, copies.Kind.AUTO)
    console.print(f"Cópia feita: {path}")


@backup_app.command("restore")
def backup_restore(
    number: Annotated[int, typer.Argument(help="Nº da cópia em ispbench backup list.", min=1)],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Não perguntar.")] = False,
    db_path: DbOption = None,
) -> None:
    """Volta a uma cópia. O que há agora é copiado antes, então dá para desfazer."""
    try:
        with RunLock(lock_path(db_path)), Database.open(db_path) as db:
            found = copies.copies(db.copies_folder)
            if number > len(found):
                raise CliError(f"não há a cópia nº {number}. Veja: ispbench backup list")
            chosen = found[number - 1]
            when = textfmt.when(chosen.made_at.astimezone(), year=True)
            now = db.runs.count()
            if not yes and not typer.confirm(
                f"Trocar as {now} medições de agora pelas {chosen.runs} da cópia de {when}?"
            ):
                raise typer.Exit(1)
            try:
                undo = copies.restore(db, chosen.path, db.copies_folder)
            except copies.BadCopyError as exc:
                raise CliError(str(exc)) from exc
    except RunInProgressError as exc:
        raise CliError(str(exc), code=3) from exc
    console.print(f"Pronto: {chosen.runs} medições da cópia de {when}.")
    console.print(f"O que havia antes ficou em {undo}")
