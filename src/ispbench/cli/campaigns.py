"""``ispbench campaign``: measuring by itself for days, and what the system's timer runs."""

from __future__ import annotations

import contextlib
import sqlite3
from dataclasses import replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from ispbench import config as config_module
from ispbench import textfmt
from ispbench.campaigns import plan, service
from ispbench.campaigns.notify import notify
from ispbench.campaigns.plan import SlotState, Stage
from ispbench.campaigns.schedule import Scheduler, SchedulerError, system_scheduler
from ispbench.cli.base import CliError, DbOption, campaign_app, console, write_json
from ispbench.cli.measure import ProgressMode, lock_path, make_toolkit, measure
from ispbench.cli.scenarios import resolve_scenario
from ispbench.domain import Campaign, Profile, SkipReason
from ispbench.i18n import tr, using
from ispbench.runner.lock import RunInProgressError, RunLock
from ispbench.services import same_room
from ispbench.storage import Database, copies


class TemplateName(StrEnum):
    WEEK = "week"
    HOURLY = "hourly"
    HALF_HOUR = "half-hour"
    MONTH = "month"
    PEAK = "peak"


class CampaignProfile(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"


SYMBOLS = {
    SlotState.DONE: "[yellow]●[/]",
    SlotState.PARTIAL: "[yellow]◐[/]",
    SlotState.FAILED: "[red]✗[/]",
    SlotState.SKIPPED: "[dim]/[/]",
    SlotState.MISSED: "[dim]○[/]",
    SlotState.PENDING: "[cyan]…[/]",
    SlotState.FUTURE: "[dim]·[/]",
}


def _scheduler() -> Scheduler:
    try:
        return system_scheduler()
    except SchedulerError as exc:
        raise CliError(str(exc), code=4) from exc


def _find(db: Database, query: str) -> Campaign:
    found = db.campaigns.find(query)
    if not found:
        raise CliError(f"nenhuma campanha corresponde a “{query}”. Veja: ispbench campaign list")
    if len(found) > 1:
        names = "; ".join(f"{c.title} ({textfmt.short_id(c.id)})" for c in found[:5])
        raise CliError(f"mais de uma campanha corresponde a “{query}”: {names}")
    return found[0]


QueryArg = Annotated[str, typer.Argument(help="Campanha (ID ou título).")]


@campaign_app.command("add")
def campaign_add(
    title: Annotated[
        str | None, typer.Argument(help="Título (padrão: o do cenário e o do modelo).")
    ] = None,
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Cenário a medir (ID ou título).")
    ] = None,
    template: Annotated[
        TemplateName,
        typer.Option(
            "--template",
            help="week (5 por dia), hourly (24), half-hour (48), month (3) ou peak (à noite).",
        ),
    ] = TemplateName.WEEK,
    days: Annotated[
        int | None, typer.Option("--days", help="Duração em dias; 0 mede até você parar.", min=0)
    ] = None,
    at: Annotated[
        str | None, typer.Option("--at", help='Ex.: "8:00, 14:00, 21:30" ou "a cada 30 min".')
    ] = None,
    speed_tests: Annotated[
        int | None,
        typer.Option(
            "--speed-tests", help="Testes de velocidade por dia (é o que gasta dados).", min=0
        ),
    ] = None,
    profile: Annotated[
        CampaignProfile, typer.Option("--profile", "-p", help="quick ou standard.")
    ] = CampaignProfile.STANDARD,
    every_link: Annotated[
        bool,
        typer.Option(
            "--every-link",
            help="Com o cabo e o Wi-Fi ligados ao mesmo tempo, mede por um e depois pelo outro.",
        ),
    ] = False,
    room: Annotated[
        str | None,
        typer.Option("--room", "-r", help="Em que cômodo o computador vai ficar, ex.: Sala."),
    ] = None,
    db_path: DbOption = None,
) -> None:
    """Agenda medições automáticas de um cenário. O computador precisa estar ligado e com você
    conectado à sua conta. Se não estiver, mede uma vez quando voltar e segue dali."""
    model = plan.template(template.value)
    try:
        times = plan.parse_times(at) if at is not None else model.times
    except ValueError as exc:
        raise CliError(f"“{exc}” não é um horário. Use algo como 08:00 ou 21:30") from exc
    if not 1 <= len(times) <= plan.MAX_TIMES:
        raise CliError(f"informe de 1 a {plan.MAX_TIMES} horários por dia")
    length = model.days if days is None else (days or None)
    speed = min(len(times), model.speed_tests_per_day if speed_tests is None else speed_tests)
    scheduler = _scheduler()
    with Database.open(db_path) as db:
        target = resolve_scenario(db, scenario)
        if every_link and target.only_one_medium:
            raise CliError(
                "este cenário é de uma conexão só. Para guardar várias nele: "
                "ispbench scenario edit CENÁRIO --medium any"
            )
        try:
            made = service.create(
                db,
                scheduler,
                target,
                title=title or f"{target.title} · {tr(model.title).lower()}",
                times=times,
                days=length,
                speed_tests_per_day=speed,
                profile=Profile(profile.value),
                every_link=every_link,
                room=same_room(db, target.id, room),
                db_path=db_path,
            )
        except SchedulerError as exc:
            raise CliError(f"o sistema não aceitou o agendamento: {exc}", code=4) from exc
        provider = config_module.load().provider
        use = service.estimate(
            db,
            target,
            profile=made.profile,
            speed_tests_per_day=speed,
            days=length,
            links=2 if every_link else 1,
            provider=provider,
        )
        first = plan.next_run(made, datetime.now().astimezone())
    console.print(f"Campanha criada: “{made.title}” (ID {textfmt.short_id(made.id)})")
    console.print(f"Horários: {plan.times_text(made.times)}, até 15 min depois, por sorteio.")
    if first is not None:
        console.print(f"Primeira medição: {textfmt.soon(first)}.")
    console.print(service.data_text(use))
    if (note := service.speed_limit_text(speed, provider, 2 if every_link else 1)) is not None:
        console.print(note)


@campaign_app.command("list")
def campaign_list(
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Lista as campanhas e quanto já foi medido."""
    with Database.open(db_path) as db:
        items = [service.info(db, c) for c in db.campaigns.list()]
    if as_json:
        write_json([_as_dict(item) for item in items])
        return
    if not items:
        console.print("Nenhuma campanha ainda. Crie uma com: ispbench campaign add")
        return
    table = Table()
    for name in ("Campanha", "Situação", "Medições", "Próxima", "ID"):
        table.add_column(name, style="dim" if name == "ID" else None)
    for item in items:
        table.add_row(
            item.campaign.title,
            tr(service.STAGE_TEXT[item.stage]),
            service.progress_text(item),
            textfmt.soon(item.next_at) if item.next_at else "—",
            textfmt.short_id(item.campaign.id),
        )
    console.print(table)


def _as_dict(item: service.CampaignInfo) -> dict[str, object]:
    c = item.campaign
    return {
        "id": c.id,
        "title": c.title,
        "scenario_id": c.scenario_id,
        "profile": str(c.profile),
        "times": list(c.times),
        "speed_tests_per_day": c.speed_tests_per_day,
        "every_link": c.every_link,
        "room": c.room,
        "starts_on": c.starts_on,
        "days": c.days,
        "stage": str(item.stage),
        "done": item.coverage.done,
        "due": item.coverage.due,
        "planned": item.coverage.planned,
        "missed": item.coverage.missed,
        "skipped": item.coverage.skipped,
        "next_at": item.next_at.isoformat() if item.next_at else None,
    }


@campaign_app.command("show")
def campaign_show(query: QueryArg, db_path: DbOption = None) -> None:
    """Mostra o mapa de uma campanha: o que foi medido, dia a dia e hora a hora."""
    with Database.open(db_path) as db:
        item = service.info(db, _find(db, query))
    c, found = item.campaign, item.coverage
    console.print(f"[bold]{c.title}[/] · {item.scenario.title}")
    state = tr(service.STAGE_TEXT[item.stage])
    line = f"{state} · {service.progress_text(item)}"
    if item.next_at:
        line += f" · próxima {textfmt.soon(item.next_at)}"
    console.print(line)
    table = Table(box=None, pad_edge=False, padding=(0, 1, 0, 0))
    table.add_column("")
    for at in found.times:
        table.add_column(at, justify="center")
    for day in found.days:
        cells = [found.slots.get((day, at)) for at in found.times]
        table.add_row(textfmt.day(day), *(SYMBOLS[s.state] if s else " " for s in cells))
    console.print(table)
    console.print(
        "● medida  ◐ em parte  [red]✗[/] falhou  / pulada  ○ perdida  · por vir", highlight=False
    )


@campaign_app.command("pause")
def campaign_pause(query: QueryArg, db_path: DbOption = None) -> None:
    """Para de medir por enquanto."""
    with Database.open(db_path) as db:
        chosen = service.pause(db, _scheduler(), _find(db, query))
    console.print(f"Pausada: “{chosen.title}”. Para continuar: ispbench campaign resume")


@campaign_app.command("resume")
def campaign_resume(query: QueryArg, db_path: DbOption = None) -> None:
    """Volta a medir uma campanha pausada."""
    with Database.open(db_path) as db:
        chosen = _find(db, query)
        if plan.stage(chosen, datetime.now().astimezone()) is Stage.ENDED:
            raise CliError("esta campanha já terminou; crie outra com: ispbench campaign add")
        try:
            service.resume(db, _scheduler(), chosen, db_path=db_path)
        except SchedulerError as exc:
            raise CliError(f"o sistema não aceitou o agendamento: {exc}", code=4) from exc
    console.print(f"Medindo de novo: “{chosen.title}”.")


@campaign_app.command("remove")
def campaign_remove(query: QueryArg, db_path: DbOption = None) -> None:
    """Apaga o agendamento. As medições feitas ficam no cenário."""
    with Database.open(db_path) as db:
        chosen = _find(db, query)
        service.remove(db, _scheduler(), chosen)
    console.print(f"Campanha removida: “{chosen.title}”. As medições dela continuam no cenário.")


@campaign_app.command("unschedule", hidden=True)
def campaign_unschedule() -> None:
    """Take every campaign out of the system's scheduler, whatever the database: what an
    uninstaller calls. The app puts them back if it is installed again."""
    try:
        scheduler = system_scheduler()
        for campaign_id in scheduler.installed():
            scheduler.remove(campaign_id)
    except SchedulerError as exc:
        raise CliError(str(exc), code=4) from exc


# --- what the timer runs --------------------------------------------------------------------------


def run_scheduled(
    campaign_id: str,
    *,
    provider: str,
    progress: ProgressMode,
    simulate: bool,
    sim_preset: str | None,
    time_scale: float | None,
    db_path: Path | None,
) -> None:
    """One scheduled moment: measure it, or note why not. It always ends well for the system:
    a network that does not answer is a result, not an error of the program."""
    settings = config_module.load()
    # What the person reads on the desktop is in the language of the app.
    with using(settings.language), Database.open(db_path) as db:
        campaign = db.campaigns.get(campaign_id)
        now = datetime.now().astimezone()
        stage = plan.stage(campaign, now) if campaign else Stage.ENDED
        if campaign is None or stage in (Stage.ENDED, Stage.PAUSED):
            _forget(campaign_id)  # deleted, ended or paused while the timer stayed behind
            return
        if stage is Stage.WAITING:
            return
        scenario = db.scenarios.get(campaign.scenario_id)
        if scenario is None:
            return
        toolkit = make_toolkit(provider, simulate=simulate, sim_preset=sim_preset)
        context = service.wait_for_network(
            toolkit.context, wait_s=0.0 if simulate else service.NETWORK_WAIT_S
        )
        links, reason = service.links_to_measure(db, campaign, scenario, toolkit, context)
        if reason is not None:
            _tell(service.record_skip(db, campaign, reason), settings.notify)
            return
        spec = plan.spec_for(campaign, now, provider, len(links))
        if provider == "ndt7" and service.mlab_tests_today(db, now) >= plan.MLAB_PER_DAY:
            spec = replace(spec, speed_s=None)  # another campaign used what M-Lab allows
        if time_scale is not None:
            spec = spec.scaled(time_scale)
        lock = RunLock(lock_path(db_path), wait_s=service.QUEUE_WAIT_S)
        try:
            lock.acquire()
        except RunInProgressError:
            _tell(service.record_skip(db, campaign, SkipReason.BUSY), settings.notify)
            return
        try:
            bundles = measure(
                db,
                toolkit,
                spec,
                scenario,
                progress=progress,
                campaign_id=campaign.id,
                room=campaign.room,
                simulate=simulate,
                links=links,
            )
        finally:
            lock.release()
        with contextlib.suppress(OSError, sqlite3.Error):
            copies.make_if_due(db, db.copies_folder)
        _tell(
            service.message_after(db, campaign, bundles),
            settings.notify,
            ending=plan.next_run(campaign, datetime.now().astimezone()) is None,
        )


def _forget(campaign_id: str) -> None:
    try:
        system_scheduler().remove(campaign_id)
    except SchedulerError as exc:
        console.print(f"O agendamento não saiu do sistema: {exc}")


def _tell(message: service.Message | None, wanted: str, *, ending: bool = False) -> None:
    if message is None:
        return
    console.print(f"{message.title}. {message.text}")
    if wanted == "all" or (wanted == "problems" and (message.problem or ending)):
        notify(message.title, message.text)
