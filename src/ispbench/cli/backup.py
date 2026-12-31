"""``ispbench backup``: everything in one file, the copies of the database, and the ways back."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from ispbench import textfmt
from ispbench.cli.base import CliError, DbOption, backup_app, console, write_json
from ispbench.cli.measure import lock_path
from ispbench.domain.clock import parse_utc
from ispbench.i18n import N_, tr
from ispbench.runner.lock import RunInProgressError, RunLock
from ispbench.storage import Database, copies


class Way(StrEnum):
    JOIN = "join"
    REPLACE = "replace"
    PLANS = "plans"


@backup_app.command("save")
def backup_save(
    file: Annotated[Path, typer.Argument(help="Onde guardar. A extensão é .ispbackup.")],
    db_path: DbOption = None,
) -> None:
    """Tudo num arquivo só, pequeno e conferido: medições, planta com a imagem, painéis, filtros,
    contatos, preços e configurações. É particular: para mandar a alguém, use ispbench export."""
    from ispbench.exchange import whole

    try:
        with Database.open(db_path) as db:
            saved = whole.save(db, file)
    except (OSError, ValueError) as exc:
        raise CliError(tr("não deu para guardar: {exc}").format(exc=exc)) from exc
    console.print(tr("Pronto e conferido: {path}").format(path=saved.path))
    console.print(
        tr(
            "{scenarios} cenários, {runs} medições e {plans} plantas em {file_size} (no "
            "banco, {before})."
        ).format(
            scenarios=saved.inside.scenarios,
            runs=saved.inside.runs,
            plans=saved.inside.plans,
            file_size=textfmt.file_size(saved.size),
            before=textfmt.file_size(saved.before),
        )
    )


@backup_app.command("load")
def backup_load(
    file: Annotated[Path, typer.Argument(help="O arquivo .ispbackup.")],
    way: Annotated[
        Way,
        typer.Option(
            "--how", help="join traz o que falta; replace troca tudo; plans traz só as plantas."
        ),
    ] = Way.JOIN,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Não perguntar.")] = False,
    db_path: DbOption = None,
) -> None:
    """Traz um backup de volta. O que há agora é copiado antes, então dá para desfazer."""
    from ispbench.exchange import whole

    try:
        with (
            RunLock(lock_path(db_path)),
            Database.open(db_path) as db,
            whole.open_backup(file) as opened,
        ):
            has = opened.inside
            console.print(
                tr("No backup: {scenarios} cenários, {runs} medições e {plans} plantas.").format(
                    scenarios=has.scenarios, runs=has.runs, plans=has.plans
                )
            )
            if way is Way.REPLACE:
                now = db.runs.count()
                if not yes and not typer.confirm(
                    tr("Trocar tudo, e as {now} medições de agora?").format(now=now)
                ):
                    raise typer.Exit(1)
                undo = whole.put_in_place(db, opened)
                console.print(tr("Pronto: tudo voltou a ser como no backup."))
            else:
                undo = copies.make(db.conn, db.copies_folder, copies.Kind.UNDO)
                if way is Way.JOIN:
                    came = whole.join(db, opened)
                else:
                    came = whole.Joined(plans=len(whole.bring_plans(db, opened)))
                console.print(
                    tr("Vieram {scenarios} cenários, {runs} medições e {plans} plantas.").format(
                        scenarios=came.scenarios, runs=came.runs, plans=came.plans
                    )
                )
    except (OSError, ValueError, copies.BadCopyError) as exc:
        raise CliError(str(exc)) from exc
    except RunInProgressError as exc:
        raise CliError(str(exc), code=3) from exc
    console.print(tr("O que havia antes ficou em {undo}").format(undo=undo))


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
        console.print(tr("Nenhuma cópia ainda. Faça uma agora com: ispbench backup make"))
        return
    table = Table()
    for name in (
        tr("Nº"),
        tr("Feita em"),
        tr("Motivo"),
        tr("Cenários"),
        tr("Medições"),
        tr("Última medição"),
    ):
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
    console.print(tr("Para voltar a uma: ispbench backup restore Nº"))


KIND_TEXT = {
    copies.Kind.AUTO: N_("semanal"),
    copies.Kind.UPDATE: N_("antes de atualizar o app"),
    copies.Kind.UNDO: N_("antes de voltar a uma cópia"),
}


@backup_app.command("make")
def backup_make(db_path: DbOption = None) -> None:
    """Faz uma cópia agora."""
    with Database.open(db_path) as db:
        path = copies.make(db.conn, db.copies_folder, copies.Kind.AUTO)
    console.print(tr("Cópia feita: {path}").format(path=path))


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
                raise CliError(
                    tr("não há a cópia nº {number}. Veja: ispbench backup list").format(
                        number=number
                    )
                )
            chosen = found[number - 1]
            when = textfmt.when(chosen.made_at.astimezone(), year=True)
            now = db.runs.count()
            if not yes and not typer.confirm(
                tr("Trocar as {now} medições de agora pelas {runs} da cópia de {when}?").format(
                    now=now, runs=chosen.runs, when=when
                )
            ):
                raise typer.Exit(1)
            try:
                undo = copies.restore(db, chosen.path, db.copies_folder)
            except copies.BadCopyError as exc:
                raise CliError(str(exc)) from exc
    except RunInProgressError as exc:
        raise CliError(str(exc), code=3) from exc
    console.print(
        tr("Pronto: {runs} medições da cópia de {when}.").format(runs=chosen.runs, when=when)
    )
    console.print(tr("O que havia antes ficou em {undo}").format(undo=undo))
