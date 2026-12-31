"""``ispbench watch``: the outage watch, on or off, and what it saw."""

from __future__ import annotations

import asyncio
import contextlib
import signal
from typing import Annotated

import typer
from rich.table import Table

from ispbench import config as config_module
from ispbench import paths, textfmt
from ispbench.analysis.cable import says as cable_says
from ispbench.campaigns.schedule import SchedulerError
from ispbench.cli.base import CliError, DbOption, console, watch_app, write_json
from ispbench.cli.scenarios import resolve_scenario
from ispbench.domain.clock import format_utc
from ispbench.i18n import tr
from ispbench.runner.lock import RunInProgressError, RunLock
from ispbench.storage import Database, SchemaTooNewError
from ispbench.watch import service
from ispbench.watch.autostart import EXIT_REPLACED, Autostart, run_arguments, system_autostart


def _autostart() -> Autostart:
    try:
        return system_autostart()
    except SchedulerError as exc:
        raise CliError(str(exc), code=4) from exc


@watch_app.callback()
def watch_status(ctx: typer.Context) -> None:
    """Diz se o vigia está ligado e o que está vendo."""
    if ctx.invoked_subcommand is not None:
        return
    state = service.current()
    if state is None:
        installed = False
        with contextlib.suppress(CliError):
            installed = _autostart().installed()
        console.print(
            tr("O vigia está ligado, mas ainda não começou a olhar.")
            if installed
            else tr("O vigia está desligado. Para ligar: ispbench watch on")
        )
        return
    title, text = service.state_text(state)
    console.print(f"{title}. {text}")


@watch_app.command("on")
def watch_on(
    scenario: Annotated[str | None, typer.Argument(help="Cenário a vigiar (ID ou título).")] = None,
    db_path: DbOption = None,
) -> None:
    """Liga o vigia, agora e sempre que você entrar na sua conta."""
    with Database.open(db_path) as db:
        target = resolve_scenario(db, scenario)
    config_module.save(config_module.load().with_(watch_scenario=target.id))
    try:
        _autostart().install(run_arguments(db_path))
    except SchedulerError as exc:
        raise CliError(tr("o sistema não aceitou: {exc}").format(exc=exc), code=4) from exc
    console.print(
        tr("Vigiando “{title}”: uma sonda por segundo, cerca de 20 MB por dia.").format(
            title=target.title
        )
    )
    console.print(tr("Para ver as quedas: ispbench watch list"))


@watch_app.command("off")
def watch_off() -> None:
    """Desliga o vigia. O que ele já viu fica guardado."""
    _autostart().remove()
    console.print(tr("Vigia desligado."))


@watch_app.command("list")
def watch_list(
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Cenário (ID ou título).")
    ] = None,
    days: Annotated[int, typer.Option("--days", help="Quantos dias para trás.", min=1)] = 30,
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """As quedas, da mais nova para a mais antiga, e quanto tempo a operadora esteve no ar."""
    with Database.open(db_path) as db:
        target = resolve_scenario(db, scenario)
        found = service.seen(db, target.id, days=days, state=service.current())
        wire = service.cable(db, target.id, days=days)
    total = found.availability(days)
    if as_json:
        write_json(
            {
                "scenario_id": target.id,
                "days": days,
                "watched_s": round(total.watched_s) if total else 0,
                "down_s": round(total.down_s) if total else 0,
                "isp_available_pct": round(total.isp_pct, 4)
                if total and total.isp_pct is not None
                else None,
                "outages": [
                    {
                        "started_at": f.outage.started_at,
                        "ended_at": f.outage.ended_at,
                        "seconds": round(f.seconds),
                        "place": str(f.outage.place),
                        "medium": str(f.outage.medium) if f.outage.medium else None,
                    }
                    for f in (total.falls if total else ())
                ],
                "cable": None
                if wire is None
                else {
                    "best_mbps": wire.best,
                    "now_mbps": wire.last,
                    "drops": [
                        {
                            "started_at": format_utc(e.start),
                            "ended_at": None if e.end is None else format_utc(e.end),
                            "before_mbps": e.before,
                            "after_mbps": e.after,
                            "runs": e.runs,
                        }
                        for e in wire.episodes
                    ],
                },
            }
        )
        return
    if wire is not None and wire.episodes:
        title, text = cable_says(wire)
        console.print(f"[yellow]![/] {title}. {text}", highlight=False)
    if total is None:
        console.print(tr("O vigia ainda não viu nada aqui. Para ligar: ispbench watch on"))
        return
    watched = textfmt.span(total.watched_s)
    console.print(
        tr("{title}: {share} do tempo com a operadora no ar, em {watched} de vigia.").format(
            title=target.title, share=service.percent_text(total.isp_pct), watched=watched
        )
    )
    if not total.falls:
        console.print(tr("Nenhuma queda."))
        return
    console.print(f"{service.falls_text(len(total.falls))}: {service.split_text(total)}.")
    table = Table()
    for name in (tr("Quando"), tr("Duração"), tr("Onde")):
        table.add_column(name)
    for fall in total.falls:
        going = fall.outage.ended_at is None
        table.add_row(
            textfmt.when(fall.start.astimezone()),
            textfmt.seconds(fall.seconds) + (tr(" (ainda fora)") if going else ""),
            tr(service.PLACE_NAME[fall.outage.place]),
        )
    console.print(table)


@watch_app.command("run", hidden=True)
def watch_run(db_path: DbOption = None) -> None:
    """The watch itself, in this very program, until it is told to stop."""
    from ispbench.watch.watcher import ProgramReplacedError, Watcher, system_world

    async def work() -> None:
        stop, loop = asyncio.Event(), asyncio.get_running_loop()
        for name in ("SIGTERM", "SIGINT"):
            with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):
                loop.add_signal_handler(getattr(signal, name), stop.set)
        await Watcher(system_world(), db_path=db_path).run(stop)

    folder = paths.data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with RunLock(folder / "watch.lock"):
            asyncio.run(work())
    except RunInProgressError:
        console.print(tr("O vigia já está rodando."))
    except ProgramReplacedError, SchemaTooNewError:
        raise typer.Exit(EXIT_REPLACED) from None
    except KeyboardInterrupt:
        pass
