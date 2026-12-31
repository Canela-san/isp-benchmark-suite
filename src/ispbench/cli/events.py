"""``ispbench event``: what happened in the home, to mark the charts and compare."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

import typer
from rich.table import Table

from ispbench import events, textfmt
from ispbench.cli.base import CliError, DbOption, console, event_app, write_json
from ispbench.cli.scenarios import resolve_scenario
from ispbench.i18n import tr
from ispbench.storage import Database

FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d", "%d/%m/%Y %H:%M", "%d/%m/%Y")


def _moment(text: str | None) -> datetime:
    if text is None:
        return datetime.now().astimezone()
    for pattern in FORMATS:
        try:
            return datetime.strptime(text.strip(), pattern).astimezone()
        except ValueError:
            continue
    raise CliError(
        tr("não entendi a data {text!r}; use 24/12/2026 14:30 ou 2026-12-24 14:30").format(
            text=text
        )
    )


@event_app.command("add")
def event_add(
    title: Annotated[str, typer.Argument(help="O que aconteceu, ex.: Troquei o roteador.")],
    at: Annotated[
        str | None, typer.Option("--at", help="Quando foi, ex.: 24/12/2026 14:30. Sem isso, agora.")
    ] = None,
    scenario: Annotated[
        str | None,
        typer.Option("--scenario", "-s", help="Só neste cenário. Sem isso, vale para todos."),
    ] = None,
    notes: Annotated[str, typer.Option("--notes", help="Anotação livre.")] = "",
    db_path: DbOption = None,
) -> None:
    """Anota um evento, para marcar os gráficos e comparar antes e depois."""
    with Database.open(db_path) as db:
        where = resolve_scenario(db, scenario).id if scenario else None
        try:
            made = events.write(db, title, _moment(at), scenario_id=where, notes=notes)
        except ValueError as exc:
            raise CliError(str(exc)) from exc
    console.print(
        tr("Anotado: {title}, em {when_text}.").format(
            title=made.title, when_text=events.when_text(made)
        ),
        highlight=False,
    )


@event_app.command("list")
def event_list(
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Os eventos, do mais novo para o mais antigo."""
    with Database.open(db_path) as db:
        found = db.milestones.list()
        titles = {s.id: s.title for s in db.scenarios.list(include_archived=True)}
    if as_json:
        write_json(
            [
                {
                    "id": e.id,
                    "at": e.at,
                    "title": e.title,
                    "scenario_id": e.scenario_id,
                    "notes": e.notes,
                }
                for e in found
            ]
        )
        return
    if not found:
        console.print(tr("Nenhum evento. Para anotar um: ispbench event add “Troquei o roteador”"))
        return
    table = Table()
    for name in ("ID", tr("Quando"), tr("O que aconteceu"), tr("Cenário")):
        table.add_column(name)
    for e in found:
        where = titles.get(e.scenario_id or "", tr("todos"))
        table.add_row(textfmt.short_id(e.id), events.when_text(e), e.title, where)
    console.print(table)


@event_app.command("delete")
def event_delete(
    event: Annotated[str, typer.Argument(help="ID do evento (o começo ou o fim basta).")],
    db_path: DbOption = None,
) -> None:
    """Apaga a anotação. As medições ficam."""
    wanted = event.replace("-", "").lower()
    with Database.open(db_path) as db:
        mine = [
            e
            for e in db.milestones.list()
            if (plain := e.id.replace("-", "")).startswith(wanted) or plain.endswith(wanted)
        ]
        if len(mine) != 1:
            raise CliError(
                tr("nenhum evento com o ID {event}").format(event=event)
                if not mine
                else tr("ID ambíguo")
            )
        db.milestones.delete(mine[0].id)
    console.print(tr("Apagado: {title}.").format(title=mine[0].title), highlight=False)
