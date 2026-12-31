"""``ispbench room``: the rooms of the home where a scenario was measured."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.table import Table

from ispbench import textfmt
from ispbench.cli.base import CliError, DbOption, console, room_app, write_json
from ispbench.cli.data import find_runs
from ispbench.cli.scenarios import resolve_scenario
from ispbench.i18n import tr
from ispbench.services import clean_room, measured, room_sides, same_room, set_room
from ispbench.storage import Database


@room_app.command("list")
def room_list(
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Cenário (ID ou título).")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Os cômodos medidos sem fio, do download mais rápido ao mais lento."""
    with Database.open(db_path) as db:
        chosen = resolve_scenario(db, scenario)
        found = room_sides(measured(db, scenario_id=chosen.id))
    if as_json:
        write_json(
            [
                {
                    "room": side.room,
                    "connection": side.connection,
                    "runs": len(side.items),
                    "download_mbps": side.download_mbps,
                    "upload_mbps": side.upload_mbps,
                    "latency_ms": side.latency_ms,
                    "gateway_ms": side.gateway_ms,
                    "signal_dbm": side.signal_dbm,
                }
                for side in found
            ]
        )
        return
    if not any(side.room for side in found):
        console.print(
            tr(
                "Nenhuma medição sem fio de “{title}” tem cômodo. Diga ao medir: ispbench run "
                "--room Quarto. Ou depois: ispbench room set Quarto ID"
            ).format(title=chosen.title)
        )
        return
    table = Table(title=chosen.title, title_justify="left")
    table.add_column(tr("Cômodo"))
    table.add_column(tr("Conexão"))
    for name in (tr("Medições"), "Download", "Upload", tr("Latência"), tr("Sinal")):
        table.add_column(name, justify="right")
    for side in found:
        table.add_row(
            side.room or tr("[dim]sem cômodo[/]"),
            side.connection,
            str(len(side.items)),
            textfmt.mbps(side.download_mbps),
            textfmt.mbps(side.upload_mbps),
            textfmt.ms(side.latency_ms),
            "—" if side.signal_dbm is None else f"{textfmt.number(side.signal_dbm, 0)} dBm",
        )
    console.print(table)


@room_app.command("set")
def room_set(
    name: Annotated[str, typer.Argument(help='O cômodo, ex.: Quarto. "" tira o que havia.')],
    run_ids: Annotated[
        list[str], typer.Argument(help="IDs das medições (os 8 últimos caracteres bastam).")
    ],
    db_path: DbOption = None,
) -> None:
    """Diz em que cômodo medições já feitas foram feitas."""
    if name.strip() and clean_room(name) is None:
        raise CliError(tr("esse nome de cômodo não serve"))
    with Database.open(db_path) as db:
        ids = find_runs(db, run_ids)
        run = db.runs.get(ids[0])
        room = same_room(db, run.scenario_id, name) if run else clean_room(name)
        n = set_room(db, ids, room)
    done = textfmt.runs(n)
    console.print(f"{done}: {room}." if room else tr("{done} sem cômodo.").format(done=done))
