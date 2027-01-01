"""``ispbench run``: one measurement, with live progress and a summary at the end.

The app runs this same command with ``--progress json`` and reads one JSON event per line
(docs/plano/05-arquitetura.md, 5.2), so there is a single way of measuring.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import signal
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Group
from rich.live import Live
from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table
from rich.text import Text

from ispbench import config as config_module
from ispbench import textfmt
from ispbench.analysis.compare import lowered
from ispbench.analysis.dns_advice import dns_advice
from ispbench.analysis.metrics import RunMetrics, run_metrics
from ispbench.cli.base import CliError, DbOption, app, console
from ispbench.cli.scenarios import resolve_scenario
from ispbench.domain import Profile, RunBundle, RunStatus, Scenario, Trigger, new_id
from ispbench.domain import flags as run_flags
from ispbench.egress import Link, through
from ispbench.egress import run as run_through
from ispbench.environment import connection_names
from ispbench.i18n import N_, tr
from ispbench.labels import MEDIUM_LABELS
from ispbench.lan.protocol import LanError
from ispbench.measured import summarize, tidy
from ispbench.runner.awake import awake
from ispbench.runner.connections import AUTO, NoSuchConnectionError, pick
from ispbench.runner.live import Broadcast
from ispbench.runner.lock import RunInProgressError, RunLock
from ispbench.runner.profiles import PROFILES, ProfileSpec
from ispbench.runner.toolkit import Toolkit
from ispbench.services import (
    chosen_services,
    limit_sentence,
    micro_side,
    micro_text,
    plan_sentence,
    same_room,
)
from ispbench.storage import Database

PHASE_LABELS = {
    "prepare": N_("Preparando"),
    "idle": N_("Latência em repouso"),
    "stability": N_("Estabilidade"),
    "speed": N_("Velocidade"),
    "download": N_("Download"),
    "upload": N_("Upload"),
    "dns": N_("DNS e páginas"),
    "route": N_("Rota"),
    "micro": N_("Microcortes"),
    "services": N_("Serviços"),
    "surroundings": N_("Redes em volta"),
}
PROFILE_LABELS = {
    Profile.QUICK: N_("Rápido"),
    Profile.STANDARD: N_("Padrão"),
    Profile.STABILITY: N_("Estabilidade"),
    Profile.LAN: N_("Rede local"),
    Profile.SWEEP: N_("Varredura"),
}
STATUS_LABELS = {
    "ok": N_("[green]concluída[/]"),
    "partial": N_("[yellow]concluída em parte[/]"),
    "failed": N_("[red]falhou[/]"),
    "cancelled": N_("[yellow]interrompida[/]"),
}


class RunProfile(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    STABILITY = "stability"
    LAN = "lan"
    SWEEP = "sweep"


class ProgressMode(StrEnum):
    TEXT = "text"
    JSON = "json"
    NONE = "none"


class Provider(StrEnum):
    CLOUDFLARE = "cloudflare"
    NDT7 = "ndt7"
    NONE = "none"


class _LiveView:
    """What the terminal shows while measuring."""

    def __init__(self, title: str, planned_s: float) -> None:
        self.heading = title
        self.planned_s = max(1.0, planned_s)
        self.progress = Progress(
            TextColumn("{task.description}"),
            BarColumn(bar_width=None),
            TextColumn("{task.percentage:>3.0f}%"),
            TimeElapsedColumn(),
            expand=True,
        )
        self.task = self.progress.add_task(tr("Preparando"), total=max(1.0, planned_s))
        self.title = title
        self.start = time.monotonic()
        self.last: dict[str, float | None] = {}
        self.lost = 0
        self.mbps: float | None = None
        self.direction: str | None = None

    def handle(self, event: dict[str, Any]) -> None:
        kind = event["event"]
        if kind == "connection_started":
            self.title = tr("{heading} · {name} ({index} de {of})").format(
                heading=self.heading, name=event["name"], index=event["index"], of=event["of"]
            )
            self.start = time.monotonic()
            self.last, self.lost, self.mbps, self.direction = {}, 0, None, None
        elif kind == "phase_started":
            label = tr(PHASE_LABELS.get(event["phase"], event["phase"]))
            self.progress.update(self.task, description=label)
            if event["phase"] in ("download", "upload"):
                self.direction, self.mbps = event["phase"], None
        elif kind == "latency":
            target = event["target"]
            if event["rtt_ms"] is None:
                self.lost += 1
            if target in ("gateway", "cloudflare") and event["ip_version"] == 4:
                self.last[target] = event["rtt_ms"]
        elif kind == "throughput":
            self.mbps = event["mbps"]
        self.progress.update(self.task, completed=time.monotonic() - self.start)

    def __rich__(self) -> Group:
        line = Text(style="dim")
        line.append(tr("Roteador {ms}").format(ms=textfmt.ms(self.last.get("gateway"))))
        line.append(f" · Internet {textfmt.ms(self.last.get('cloudflare'))}")
        if self.direction and self.mbps is not None:
            line.append(f" · {self.direction.capitalize()} {textfmt.mbps(self.mbps)}")
        if self.lost:
            line.append(tr(" · {lost} sondas sem resposta").format(lost=self.lost))
        return Group(Text(self.title, style="bold"), self.progress, line)


def print_summary(
    bundle: RunBundle, metrics: RunMetrics, elapsed_s: float, scenario: Scenario | None = None
) -> None:
    run = bundle.run
    status = tr(STATUS_LABELS.get(str(run.status), str(run.status)))
    console.print(
        tr("\nMedição {status} em {seconds} · ID {short_id}").format(
            status=status, seconds=textfmt.seconds(elapsed_s), short_id=textfmt.short_id(run.id)
        )
    )
    table = Table(show_header=False, box=None, pad_edge=False, padding=(0, 3, 0, 0))
    for _ in range(4):
        table.add_column()
    if run.profile is Profile.LAN:
        _print_lan(metrics)
        return
    bloat = metrics.bufferbloat_grade or "—"
    if metrics.bufferbloat_ms is not None:
        bloat += tr(" (+{ms} com a rede ocupada)").format(ms=textfmt.ms(metrics.bufferbloat_ms))
    m = metrics
    rows = [
        ("Download", textfmt.mbps(m.download_mbps), "Upload", textfmt.mbps(m.upload_mbps)),
        (tr("Latência"), textfmt.ms(m.latency_ms), "Jitter", textfmt.ms(m.jitter_ms)),
        (tr("Perda"), textfmt.pct(m.loss_pct), "Bufferbloat", bloat),
        (
            tr("Até o roteador"),
            textfmt.ms(m.gateway_ms),
            tr("Até a operadora"),
            textfmt.ms(m.isp_edge_ms),
        ),
        (
            tr("DNS do sistema"),
            textfmt.ms(m.dns_system_ms),
            tr("Jogos em SP"),
            textfmt.ms(m.games_ms),
        ),
    ]
    if m.micro_cuts is not None:
        rows.append((tr("Microcortes"), micro_text(m), *_slowest(m)))
    for left, left_value, right, right_value in rows:
        table.add_row(f"[dim]{left}[/]", left_value, f"[dim]{right}[/]", right_value)
    console.print(table)
    side = tr("Microcortes: {where}").format(where=lowered(micro_side(m))) if m.micro_cuts else ""
    for sentence in (plan_sentence(m, scenario), limit_sentence(m, scenario), side):
        if sentence:
            console.print(sentence, highlight=False)
    if metrics.outages:
        console.print(
            tr("[red]Quedas:[/] {outages} ({seconds} sem resposta)").format(
                outages=metrics.outages, seconds=textfmt.seconds(metrics.outage_s)
            )
        )
    notes = [run_flags.describe(f) for f in run.flags if f != run_flags.OUTAGE]
    for note in notes:
        console.print(f"[yellow]![/] {note}")
    advice = dns_advice([metrics])
    if advice is not None:
        console.print(f"[yellow]![/] {advice.title}. {advice.text}")
        console.print(tr("  Para comparar com outros: ispbench tool dns"))


def _slowest(m: RunMetrics) -> tuple[str, str]:
    """The service that took longest to pick up."""
    known = [(ms, name) for name, ms in m.services if ms is not None]
    if not known:
        return ("", "")
    ms, name = max(known)
    return (tr("Serviço mais lento"), f"{name}, {textfmt.ms(ms)}")


def print_side_by_side(bundles: Sequence[RunBundle]) -> None:
    """The same test through each connection, one column for each."""
    found = [run_metrics(b) for b in bundles]
    table = Table(box=None, pad_edge=False, padding=(0, 3, 0, 0))
    table.add_column("")
    for name in connection_names([b.run for b in bundles]):
        table.add_column(name, justify="right")
    rows: list[tuple[str, Callable[[RunMetrics], str]]] = [
        ("Download", lambda m: textfmt.mbps(m.download_mbps)),
        ("Upload", lambda m: textfmt.mbps(m.upload_mbps)),
        (tr("Latência"), lambda m: textfmt.ms(m.latency_ms)),
        ("Jitter", lambda m: textfmt.ms(m.jitter_ms)),
        (tr("Perda"), lambda m: textfmt.pct(m.loss_pct)),
        ("Bufferbloat", lambda m: m.bufferbloat_grade or "—"),
        (tr("Até o roteador"), lambda m: textfmt.ms(m.gateway_ms)),
        ("ID", lambda m: textfmt.short_id(m.run_id)),
    ]
    for name, text in rows:
        table.add_row(f"[dim]{name}[/]", *(text(m) for m in found))
    console.print()
    console.print(table)


def _print_lan(m: RunMetrics) -> None:
    table = Table(show_header=False, box=None, pad_edge=False, padding=(0, 3, 0, 0))
    for name, value in (
        (tr("Recebendo do parceiro"), textfmt.mbps(m.lan_download_mbps)),
        (tr("Enviando ao parceiro"), textfmt.mbps(m.lan_upload_mbps)),
        (tr("Latência até o parceiro"), textfmt.ms(m.partner_ms)),
        ("Jitter", textfmt.ms(m.partner_jitter_ms)),
        (tr("Até o roteador"), textfmt.ms(m.gateway_ms)),
    ):
        table.add_row(f"[dim]{name}[/]", value)
    console.print(table)


def _spec(profile: RunProfile, minutes: float | None, scale: float | None) -> ProfileSpec:
    spec = PROFILES[Profile(profile.value)]
    if minutes is not None:
        if profile is not RunProfile.STABILITY:
            raise CliError(tr("--minutes vale só para o perfil stability"))
        if not 1 <= minutes <= 24 * 60:
            raise CliError(tr("--minutes vai de 1 a 1440"))
        spec = spec.with_duration(minutes)
    if scale is not None:
        spec = spec.scaled(scale)
    return spec


@app.command()
def run(
    scenario: Annotated[
        str | None,
        typer.Option(
            "--scenario", "-s", help="Cenário (ID ou título). Sem ele, usa o único que há."
        ),
    ] = None,
    profile: Annotated[
        RunProfile,
        typer.Option(
            "--profile",
            "-p",
            help="quick (~1 min), standard (~4 min), stability, sweep (~20 s, para andar pela "
            "casa) ou lan (contra outro computador da casa; veja ispbench serve).",
        ),
    ] = RunProfile.STANDARD,
    minutes: Annotated[
        float | None, typer.Option("--minutes", help="Duração do perfil stability, em minutos.")
    ] = None,
    title: Annotated[
        str | None, typer.Option("--title", "-t", help="Título desta medição.")
    ] = None,
    notes: Annotated[str, typer.Option("--notes", help="Anotações desta medição.")] = "",
    room: Annotated[
        str | None,
        typer.Option("--room", "-r", help="Em que cômodo o computador está, ex.: Quarto."),
    ] = None,
    spot: Annotated[
        str | None,
        typer.Option("--spot", hidden=True, help="Onde na planta, em metros: 3.5,2"),
    ] = None,
    floor: Annotated[
        str | None, typer.Option("--floor", hidden=True, help="Em que andar da planta.")
    ] = None,
    provider: Annotated[
        Provider | None,
        typer.Option("--provider", help="Teste de velocidade (padrão: o da configuração)."),
    ] = None,
    accept_mlab: Annotated[
        bool,
        typer.Option(
            "--accept-mlab",
            help="Aceito que o M-Lab publique o resultado com o meu IP (necessário para ndt7).",
        ),
    ] = False,
    progress: Annotated[
        ProgressMode, typer.Option("--progress", help="text, json (um evento por linha) ou none.")
    ] = ProgressMode.TEXT,
    wait: Annotated[
        float, typer.Option("--wait", help="Segundos para esperar outra medição terminar.", min=0)
    ] = 0.0,
    partner: Annotated[
        str | None,
        typer.Option("--partner", help="Perfil lan: endereço do parceiro (sem ele, procura)."),
    ] = None,
    code: Annotated[
        str, typer.Option("--code", help="Perfil lan: código mostrado no parceiro.")
    ] = "",
    via: Annotated[
        str,
        typer.Option(
            "--via",
            help="Por onde medir, com mais de uma conexão ligada: cabo, wifi, o nome da placa ou "
            "all (cada uma, uma depois da outra). Sem ela, a do cenário ou a que o sistema usa.",
        ),
    ] = AUTO,
    campaign: Annotated[
        str | None,
        typer.Option(
            "--campaign",
            help="Mede como parte desta campanha. É o que o agendador do sistema chama.",
        ),
    ] = None,
    simulate: Annotated[
        bool,
        typer.Option("--simulate", help="Usa uma rede simulada (demonstração); exige --db."),
    ] = False,
    time_scale: Annotated[
        float | None, typer.Option("--time-scale", hidden=True, min=0.001)
    ] = None,
    sim_preset: Annotated[str | None, typer.Option("--sim-preset", hidden=True)] = None,
    control: Annotated[
        bool,
        typer.Option(
            "--control",
            hidden=True,
            help="Lê comandos da entrada padrão: a linha 'cancel' interrompe a medição.",
        ),
    ] = False,
    db_path: DbOption = None,
) -> None:
    """Mede a conexão agora e guarda o resultado."""
    settings = config_module.load()
    chosen = provider.value if provider else settings.provider
    if chosen == "ndt7" and not (accept_mlab or settings.ndt7_consent):
        raise CliError(
            tr(
                "o M-Lab publica cada resultado do NDT7 junto com o seu IP. Para usar mesmo "
                "assim, rode de novo com --accept-mlab"
            )
        )
    if simulate and db_path is None:
        raise CliError(tr("medições simuladas vão num banco à parte: informe --db ARQUIVO"))
    if campaign is not None:
        from ispbench.cli.campaigns import run_scheduled

        run_scheduled(
            campaign,
            provider=chosen,
            progress=progress,
            simulate=simulate,
            sim_preset=sim_preset,
            time_scale=time_scale,
            db_path=db_path,
        )
        return
    spec = _spec(profile, minutes, time_scale if time_scale else (0.05 if simulate else None))

    against = (partner, code) if profile is RunProfile.LAN else None
    toolkit = make_toolkit("none" if against else chosen, simulate=simulate, sim_preset=sim_preset)
    try:
        lock = RunLock(lock_path(db_path), wait_s=wait)
        lock.acquire()
    except RunInProgressError as exc:
        hint = tr("Para esperar a vez, use --wait 900")
        raise CliError(f"{exc}. {hint}", code=3) from exc
    try:
        with Database.open(db_path) as db:
            target = resolve_scenario(db, scenario, create_default=True)
            if db.migration.backup is not None:
                console.print(
                    tr("Backup do banco antes de atualizá-lo: {backup}").format(
                        backup=db.migration.backup
                    )
                )
            links: list[Link | None] = [None]
            if against is None:
                links = pick(toolkit.links(), target, via)
            bundles = measure(
                db,
                toolkit,
                spec,
                target,
                title=title,
                notes=notes,
                room=same_room(db, target.id, room),
                spot=_spot(spot),
                floor=floor,
                progress=progress,
                simulate=simulate,
                control=control,
                against=against,
                links=links,
                lock=lock,
            )
    except NoSuchConnectionError as exc:
        raise CliError(str(exc)) from exc
    except LanError as exc:
        raise CliError(str(exc), code=5) from exc
    finally:
        lock.release()
    if all(b.run.status is RunStatus.FAILED for b in bundles):
        raise typer.Exit(1)


def _spot(text: str | None) -> tuple[float, float] | None:
    if text is None:
        return None
    try:
        x, y = (float(part) for part in text.split(","))
    except ValueError:
        raise CliError(tr("--spot são dois números em metros, ex.: 3.5,2")) from None
    return x, y


def lock_path(db_path: Path | None) -> Path | None:
    return Path(db_path).parent / "run.lock" if db_path else None


def make_toolkit(provider: str, *, simulate: bool, sim_preset: str | None) -> Toolkit:
    from ispbench.runner.toolkit import system_toolkit

    if not simulate:
        return system_toolkit(provider=provider, services=chosen_services(config_module.load()))
    from ispbench.simnet import PRESETS, SimNetwork

    if sim_preset is not None and sim_preset not in PRESETS:
        raise CliError(
            tr("rede simulada desconhecida: {name} ({known})").format(
                name=sim_preset, known=", ".join(PRESETS)
            )
        )
    make_preset = PRESETS.get(sim_preset or "")
    toolkit = SimNetwork(make_preset() if make_preset else None).toolkit()
    if provider == "none":
        toolkit.speed = None
    return toolkit


def measure(
    db: Database,
    toolkit: Toolkit,
    spec: ProfileSpec,
    scenario: Scenario,
    *,
    title: str | None = None,
    notes: str = "",
    room: str | None = None,
    spot: tuple[float, float] | None = None,
    floor: str | None = None,
    progress: ProgressMode = ProgressMode.NONE,
    campaign_id: str | None = None,
    simulate: bool = False,
    control: bool = False,
    against: tuple[str | None, str] | None = None,
    links: Sequence[Link | None] = (None,),
    no_speed: str | None = None,
    lock: RunLock | None = None,
) -> list[RunBundle]:
    """Run, save and show one measurement, or one for each of ``links``, in order. Interrupted, it
    saves what it has and exits 130. ``against`` is the partner computer of a test of the home
    network: its address, or ``None`` to look for it, and its code. ``no_speed``: why ``spec`` came
    without the speed test, to keep with the run. ``lock``: the one this run holds, beside which it
    tells what it is doing to whoever wants to follow (``ispbench.runner.live``)."""
    from ispbench.cli.lan import partner_session
    from ispbench.lan.measure import LanRunner
    from ispbench.runner.core import Runner
    from ispbench.targets import Catalog

    view: _LiveView | None = None
    if progress is ProgressMode.JSON:
        reader_gone = False

        def sink(event: dict[str, Any]) -> None:
            # The app may close while a run goes on (docs/adr/0003): measure and save anyway.
            nonlocal reader_gone
            if reader_gone:
                return
            try:
                sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            except OSError, ValueError:
                reader_gone = True

    elif progress is ProgressMode.TEXT:
        label = tr(PROFILE_LABELS[spec.profile])
        view = _LiveView(
            tr("Medindo “{title}” · perfil {label} (≈ {time})").format(
                title=scenario.title, label=label, time=textfmt.seconds(spec.planned_s)
            ),
            spec.planned_s,
        )
        sink = view.handle
    else:

        def sink(event: dict[str, Any]) -> None:
            return None

    live: Broadcast | None = None
    if lock is not None:
        campaign = db.campaigns.get(campaign_id) if campaign_id else None
        told = live = Broadcast(
            lock,
            {
                "campaign_id": campaign_id,
                "campaign": campaign.title if campaign else None,
                "scenario_id": scenario.id,
                "scenario": scenario.title,
                "room": room,
                "profile": str(spec.profile),
                "legs": len(links),
            },
        )
        show = sink

        def sink(event: dict[str, Any]) -> None:
            show(event)
            told.tell(event)

    options: dict[str, Any] = {
        "trigger": Trigger.SCHEDULED if campaign_id else Trigger.MANUAL,
        "campaign_id": campaign_id,
        "title": title,
        "notes": notes,
        "room": room,
        "spot": spot,
        "floor": floor,
        "no_speed": no_speed,
        "sink": sink,
    }
    saved: list[RunBundle] = []
    collection = new_id() if len(links) > 1 else None
    """What the runs of one test, each through its own connection, have in common."""

    def save(bundle: RunBundle) -> None:
        extra: dict[str, Any] = {}
        if simulate:
            extra["simulated"] = True
        if collection is not None:
            extra["collection"] = collection
        if extra:
            context = {**bundle.run.context, **extra}
            bundle = replace(bundle, run=replace(bundle.run, context=context))
        if db.scenarios.get(scenario.id) is None:
            return  # deleted while it was being measured: there is nowhere to keep this
        if campaign_id is not None and db.campaigns.get(campaign_id) is None:
            bundle = replace(bundle, run=replace(bundle.run, campaign_id=None))
        db.runs.add(bundle)
        if db.runs.mark_ports(scenario.id):  # it takes knowing the runs before to say it is slow
            marked = db.runs.get(bundle.run.id)
            if marked is not None:
                bundle = replace(bundle, run=replace(bundle.run, flags=marked.flags))
        saved.append(bundle)

    async def work() -> None:
        loop, task = asyncio.get_running_loop(), asyncio.current_task()
        if control:
            _watch_stdin(loop, task)
        if live is not None and task is not None:
            live.when_asked_to_stop(partial(loop.call_soon_threadsafe, task.cancel))
        if task is not None:
            # Signing out or shutting down ends a scheduled run: keep what it measured.
            with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):
                loop.add_signal_handler(signal.SIGTERM, task.cancel)
        if against is not None:
            async with partner_session(*against) as (speed, echo):
                toolkit.speed = speed
                toolkit.catalog = Catalog(version=toolkit.catalog.version, targets=())
                await LanRunner(toolkit, spec, scenario, echo=echo, **options).run(save)
            return
        for index, link in enumerate(links, start=1):
            if link is not None and collection is not None:
                sink(
                    {
                        "event": "connection_started",
                        "index": index,
                        "of": len(links),
                        "interface": link.interface,
                        "medium": str(link.medium),
                        "name": tr(MEDIUM_LABELS[link.medium]),
                    }
                )
            with through(link):
                await Runner(toolkit, spec, scenario, **options).run(save)

    start = time.monotonic()
    try:
        with contextlib.nullcontext() if simulate else awake(), live or contextlib.nullcontext():
            if view is not None:
                with Live(view, console=console, refresh_per_second=4, transient=True):
                    run_through(work())
            else:
                run_through(work())
    except KeyboardInterrupt, asyncio.CancelledError:
        if saved and progress is not ProgressMode.JSON:
            console.print(
                tr(
                    "\nMedição interrompida; o que foi medido ficou guardado (ID {short_id})."
                ).format(short_id=textfmt.short_id(saved[0].run.id))
            )
        raise typer.Exit(130) from None
    summarize(db, [bundle.run.id for bundle in saved])
    tidy(db, budget_s=2.0)
    if progress is ProgressMode.JSON:
        for bundle in saved:
            summary = metrics_dict(run_metrics(bundle))
            line = json.dumps({"event": "summary", **summary}, ensure_ascii=False)
            sys.stdout.write(line + "\n")
    elif progress is ProgressMode.TEXT:
        if len(saved) == 1:
            elapsed = time.monotonic() - start
            print_summary(saved[0], run_metrics(saved[0]), elapsed, scenario)
        else:
            print_side_by_side(saved)
    return saved


def _watch_stdin(loop: asyncio.AbstractEventLoop, task: asyncio.Task[Any] | None) -> None:
    """Cancel ``task`` when the line ``cancel`` arrives. The end of the input is not a request
    to stop: it only means the app was closed, and the run goes on."""

    def watch() -> None:
        for line in sys.stdin:
            # A controller may start its input with a byte-order mark (PowerShell does).
            if line.lstrip("\ufeff").strip() == "cancel" and task is not None:
                loop.call_soon_threadsafe(task.cancel)
                return

    threading.Thread(target=watch, name="ispbench-control", daemon=True).start()


def metrics_dict(metrics: RunMetrics) -> dict[str, Any]:
    from dataclasses import fields

    data: dict[str, Any] = {}
    for field in fields(metrics):
        value = getattr(metrics, field.name)
        if field.name == "local_time":
            value = value.isoformat()
        elif isinstance(value, tuple):
            value = list(value)
        data[field.name] = value
    return data
