"""``ispbench campaign``: measuring by itself for days, and what the system's timer runs."""

from __future__ import annotations

import contextlib
import importlib
import sqlite3
import sys
from dataclasses import replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from ispbench import config as config_module
from ispbench import reading, textfmt
from ispbench.analysis.compare import lowered
from ispbench.campaigns import courtesy, plan, service
from ispbench.campaigns.notify import tell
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
from ispbench.watch.autostart import system_autostart


class TemplateName(StrEnum):
    WEEK = "week"
    HOURLY = "hourly"
    HALF_HOUR = "half-hour"
    MONTH = "month"
    PEAK = "peak"


class BatteryRule(StrEnum):
    NORMAL = "normal"
    LATENCY = "latency"
    WAIT = "wait"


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
        raise CliError(
            tr("nenhuma campanha corresponde a “{query}”. Veja: ispbench campaign list").format(
                query=query
            )
        )
    if len(found) > 1:
        names = "; ".join(f"{c.title} ({textfmt.short_id(c.id)})" for c in found[:5])
        raise CliError(
            tr("mais de uma campanha corresponde a “{query}”: {names}").format(
                query=query, names=names
            )
        )
    return found[0]


QueryArg = Annotated[str, typer.Argument(help="Campanha (ID ou título).")]


@campaign_app.command("add")
def campaign_add(
    title: Annotated[
        str | None, typer.Argument(help="Título (padrão: o do cenário e a frequência).")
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
        raise CliError(
            tr("“{exc}” não é um horário. Use algo como 08:00 ou 21:30").format(exc=exc)
        ) from exc
    if not 1 <= len(times) <= plan.MAX_TIMES:
        raise CliError(tr("informe de 1 a {most} horários por dia").format(most=plan.MAX_TIMES))
    length = model.days if days is None else (days or None)
    speed = min(len(times), model.speed_tests_per_day if speed_tests is None else speed_tests)
    scheduler = _scheduler()
    with Database.open(db_path) as db:
        target = resolve_scenario(db, scenario)
        if every_link and target.only_one_medium:
            raise CliError(
                tr(
                    "este cenário é de uma conexão só. Para guardar várias nele: ispbench scenario "
                    "edit CENÁRIO --medium any"
                )
            )
        try:
            made = service.create(
                db,
                scheduler,
                target,
                title=title or f"{target.title} · {plan.often_text(times)}",
                times=times,
                days=length,
                speed_tests_per_day=speed,
                profile=Profile(profile.value),
                every_link=every_link,
                room=same_room(db, target.id, room),
                db_path=db_path,
            )
        except SchedulerError as exc:
            raise CliError(
                tr("o sistema não aceitou o agendamento: {exc}").format(exc=exc), code=4
            ) from exc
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
    console.print(
        tr("Campanha criada: “{title}” (ID {id})").format(
            title=made.title, id=textfmt.short_id(made.id)
        )
    )
    console.print(
        tr("Horários: {times}, até 15 min depois, por sorteio.").format(
            times=plan.times_text(made.times)
        )
    )
    if first is not None:
        console.print(tr("Primeira medição: {soon}.").format(soon=textfmt.soon(first)))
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
        used_mb = service.used_this_month(db)
    if as_json:
        write_json([_as_dict(item) for item in items])
        return
    if not items:
        console.print(tr("Nenhuma campanha ainda. Crie uma com: ispbench campaign add"))
        return
    table = Table()
    for name in (tr("Campanha"), tr("Situação"), tr("Medições"), tr("Próxima"), "ID"):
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
    settings = config_module.load()
    if (text := courtesy.pause_text(settings, datetime.now().astimezone())) is not None:
        console.print(tr("{text}. Para voltar: ispbench campaign resume").format(text=text))
    console.print(service.usage_text(used_mb, settings.monthly_limit_gb))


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
        line += tr(" · próxima {soon}").format(soon=textfmt.soon(item.next_at))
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
        tr("● medida  ◐ em parte  [red]✗[/] falhou  / pulada  ○ perdida  · por vir"),
        highlight=False,
    )


OptionalQuery = Annotated[
    str | None, typer.Argument(help="Campanha (ID ou título). Sem dizer qual, todas.")
]


@campaign_app.command("pause")
def campaign_pause(
    query: OptionalQuery = None,
    hours: Annotated[
        float | None,
        typer.Option(
            "--hours", help="Todas voltam sozinhas depois deste tempo.", min=0.1, max=24 * 365
        ),
    ] = None,
    until_tomorrow: Annotated[
        bool, typer.Option("--until-tomorrow", help="Todas voltam sozinhas amanhã de manhã.")
    ] = False,
    db_path: DbOption = None,
) -> None:
    """Para de medir por enquanto: uma campanha, ou todas por um tempo."""
    if query is not None:
        if hours is not None or until_tomorrow:
            raise CliError(tr("--hours e --until-tomorrow valem para todas: não diga a campanha"))
        with Database.open(db_path) as db:
            chosen = service.pause(db, _scheduler(), _find(db, query))
        console.print(
            tr("Pausada: “{title}”. Para continuar: ispbench campaign resume").format(
                title=chosen.title
            )
        )
        return
    now = datetime.now().astimezone()
    until = config_module.BY_HAND
    if hours is not None:
        until = courtesy.for_hours(now, hours)
    elif until_tomorrow:
        until = courtesy.until_tomorrow(now)
    settings = config_module.load().with_(paused_until=until)
    config_module.save(settings)
    console.print(
        tr("Campanhas: {pause}.").format(pause=lowered(courtesy.pause_text(settings, now) or ""))
    )
    console.print(tr("Para voltar antes: ispbench campaign resume"))


@campaign_app.command("rules")
def campaign_rules(
    month_gb: Annotated[
        float | None,
        typer.Option("--month-gb", help="Limite de internet por mês, em GB; 0 tira o limite.",
                     min=0),
    ] = None,
    quiet: Annotated[
        str | None,
        typer.Option("--quiet", help='Sem teste de velocidade neste horário: "9:00-12:00"; '
                     '"não" tira a regra.'),
    ] = None,
    weekdays: Annotated[
        bool | None,
        typer.Option("--weekdays/--every-day", help="O horário vale só nos dias úteis, ou todos."),
    ] = None,
    battery: Annotated[
        BatteryRule | None,
        typer.Option("--battery", help="Na bateria: normal, latency (só latência) ou wait."),
    ] = None,
    wait_when_busy: Annotated[
        bool | None,
        typer.Option("--wait-when-busy/--no-wait-when-busy",
                     help="Esperar a rede ficar livre antes do teste de velocidade."),
    ] = None,
    metered: Annotated[
        bool | None,
        typer.Option("--metered/--no-metered",
                     help="Testar a velocidade também na internet do celular."),
    ] = None,
) -> None:  # fmt: skip
    """Mostra ou muda quando as campanhas esperam, para não atrapalhar."""
    settings = config_module.load()
    changes: dict[str, object] = {}
    if month_gb is not None:
        changes["monthly_limit_gb"] = month_gb
    if quiet is not None:
        if quiet.strip().casefold() in ("não", "nao", "no", "none"):
            changes["quiet_days"] = "none"
        else:
            try:
                start, end = (plan.parse_times(x)[0] for x in quiet.split("-"))
            except ValueError, IndexError:
                raise CliError(tr("informe um intervalo, ex.: --quiet 9:00-12:00")) from None
            changes |= {"quiet_from": start, "quiet_to": end}
            changes["quiet_days"] = "every" if settings.quiet_days == "none" else (
                settings.quiet_days
            )  # fmt: skip
    if weekdays is not None and changes.get("quiet_days", settings.quiet_days) != "none":
        changes["quiet_days"] = "weekdays" if weekdays else "every"
    if battery is not None:
        changes["battery"] = battery.value
    if wait_when_busy is not None:
        changes["wait_when_busy"] = wait_when_busy
    if metered is not None:
        changes["speed_on_metered"] = metered
    if changes:
        settings = settings.with_(**changes)
        config_module.save(settings)
    if (text := courtesy.pause_text(settings, datetime.now().astimezone())) is not None:
        console.print(f"{text}.")
    for line in courtesy.rules_text(settings) or [tr("Nenhuma regra: as campanhas medem sempre.")]:
        console.print(f"• {line}")


@campaign_app.command("edit")
def campaign_edit(
    query: QueryArg,
    title: Annotated[str | None, typer.Option("--title", help="Outro título.")] = None,
    days: Annotated[
        int | None, typer.Option("--days", help="Duração em dias; 0 mede até você parar.", min=0)
    ] = None,
    at: Annotated[
        str | None, typer.Option("--at", help='Ex.: "8:00, 14:00, 21:30" ou "a cada 30 min".')
    ] = None,
    speed_tests: Annotated[
        int | None, typer.Option("--speed-tests", help="Testes de velocidade por dia.", min=0)
    ] = None,
    profile: Annotated[
        CampaignProfile | None, typer.Option("--profile", "-p", help="quick ou standard.")
    ] = None,
    room: Annotated[
        str | None, typer.Option("--room", "-r", help="Em que cômodo o computador fica.")
    ] = None,
    db_path: DbOption = None,
) -> None:
    """Muda uma campanha sem recriar: o que ela já mediu continua dela."""
    with Database.open(db_path) as db:
        chosen = _find(db, query)
        try:
            times = plan.parse_times(at) if at is not None else chosen.times
        except ValueError as exc:
            raise CliError(
                tr("“{exc}” não é um horário. Use algo como 08:00 ou 21:30").format(exc=exc)
            ) from exc
        if not 1 <= len(times) <= plan.MAX_TIMES:
            raise CliError(tr("informe de 1 a {most} horários por dia").format(most=plan.MAX_TIMES))
        wanted = chosen.speed_tests_per_day if speed_tests is None else speed_tests
        try:
            changed = service.edit(
                db,
                _scheduler(),
                chosen,
                db_path=db_path,
                title=(title or "").strip() or chosen.title,
                times=times,
                days=chosen.days if days is None else (days or None),
                speed_tests_per_day=min(len(times), wanted),
                profile=Profile(profile.value) if profile else chosen.profile,
                room=same_room(db, chosen.scenario_id, room) if room else chosen.room,
            )
        except SchedulerError as exc:
            raise CliError(
                tr("o sistema não aceitou o agendamento: {exc}").format(exc=exc), code=4
            ) from exc
        item = service.info(db, changed)
    console.print(
        tr("Campanha mudada: “{title}” · {times}").format(
            title=changed.title, times=plan.times_text(changed.times)
        )
    )
    line = f"{tr(service.STAGE_TEXT[item.stage])} · {service.progress_text(item)}"
    if item.next_at is not None:
        line += tr(" · próxima {soon}").format(soon=textfmt.soon(item.next_at))
    console.print(line)


@campaign_app.command("resume")
def campaign_resume(query: OptionalQuery = None, db_path: DbOption = None) -> None:
    """Volta a medir: uma campanha pausada, ou todas."""
    if query is None:
        config_module.save(config_module.load().with_(paused_until=""))
        console.print(tr("As campanhas voltaram a medir nos horários delas."))
        return
    with Database.open(db_path) as db:
        chosen = _find(db, query)
        if plan.stage(chosen, datetime.now().astimezone()) is Stage.ENDED:
            raise CliError(tr("esta campanha já terminou; crie outra com: ispbench campaign add"))
        try:
            service.resume(db, _scheduler(), chosen, db_path=db_path)
        except SchedulerError as exc:
            raise CliError(
                tr("o sistema não aceitou o agendamento: {exc}").format(exc=exc), code=4
            ) from exc
    console.print(tr("Medindo de novo: “{title}”.").format(title=chosen.title))


@campaign_app.command("remove")
def campaign_remove(query: QueryArg, db_path: DbOption = None) -> None:
    """Apaga o agendamento. As medições feitas ficam no cenário."""
    with Database.open(db_path) as db:
        chosen = _find(db, query)
        service.remove(db, _scheduler(), chosen)
    console.print(
        tr("Campanha removida: “{title}”. As medições dela continuam no cenário.").format(
            title=chosen.title
        )
    )


@campaign_app.command("unschedule", hidden=True)
def campaign_unschedule() -> None:
    """Take every campaign, and the outage watch, out of the system, whatever the database: what an
    uninstaller calls. The app puts the campaigns back if it is installed again."""
    try:
        scheduler = system_scheduler()
        for campaign_id in scheduler.installed():
            scheduler.remove(campaign_id)
        system_autostart().remove()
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
        _ready_for_the_end()
        toolkit = make_toolkit(provider, simulate=simulate, sim_preset=sim_preset)
        context = service.wait_for_network(
            toolkit.context, wait_s=0.0 if simulate else service.NETWORK_WAIT_S
        )
        links, reason = service.links_to_measure(db, campaign, scenario, toolkit, context)
        reason = reason or courtesy.why_not_now(settings, now, on_battery=context.on_battery)
        if reason is not None:
            _tell(service.record_skip(db, campaign, reason), settings.notify)
            return
        spec = plan.spec_for(campaign, now, provider, len(links))
        no_speed = None
        if spec.speed_s:
            no_speed = service.why_no_speed(
                db, settings, campaign, scenario, now,
                provider=provider,
                links=len(links),
                metered=toolkit.metered(context) if toolkit.metered is not None else None,
                on_battery=context.on_battery,
            )  # fmt: skip
        if no_speed is not None:
            spec = replace(spec, speed_s=None)
        elif settings.wait_when_busy:
            spec = replace(spec, patience_s=courtesy.PATIENCE_S)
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
                no_speed=no_speed,
                lock=lock,
            )
        except typer.Exit:
            return  # somebody asked it to end, or the session closed: what was measured is kept
        finally:
            lock.release()
        with contextlib.suppress(OSError, sqlite3.Error):
            copies.weekly(db, settings.copies_to)
        if not bundles or db.campaigns.get(campaign.id) is None:
            return  # deleted meanwhile: nobody is waiting for news of it
        _tell(
            service.message_after(db, campaign, bundles),
            settings.notify,
            ending=plan.next_run(campaign, datetime.now().astimezone()) is None,
        )


def _ready_for_the_end() -> None:
    """Read from the disk now what is only used after measuring. An update of the app in these
    minutes replaces its files, and a part read then would come out broken."""
    reading.everything()
    for name in ("_strptime", "glob"):  # the weekly copies
        importlib.import_module(name)
    if sys.platform == "win32":
        importlib.import_module("rich._windows_renderer")  # the old terminal

    from ispbench import phone  # noqa: F401 - the notice on the phone


def _forget(campaign_id: str) -> None:
    try:
        system_scheduler().remove(campaign_id)
    except SchedulerError as exc:
        console.print(tr("O agendamento não saiu do sistema: {exc}").format(exc=exc))


def _tell(message: service.Message | None, wanted: str, *, ending: bool = False) -> None:
    if message is None:
        return
    # As it is: what the person wrote in the title is not formatting.
    console.print(f"{message.title}. {message.text}", markup=False, emoji=False)
    if wanted == "all" or (wanted == "problems" and (message.problem or ending)):
        tell(message.title, message.text)
