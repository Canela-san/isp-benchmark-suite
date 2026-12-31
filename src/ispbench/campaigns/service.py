"""Campaigns end to end: the database, the system's scheduler, and what to do when a timer fires."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from ispbench import paths, textfmt
from ispbench.analysis.cable import is_below
from ispbench.analysis.metrics import run_metrics
from ispbench.campaigns import courtesy, plan
from ispbench.campaigns.courtesy import NoSpeed
from ispbench.campaigns.plan import Coverage, DataUse, Stage
from ispbench.campaigns.schedule import Scheduler, SchedulerError
from ispbench.config import BY_HAND, Config
from ispbench.domain import (
    Campaign,
    CampaignSkip,
    Medium,
    Profile,
    RunBundle,
    RunStatus,
    Scenario,
    SkipReason,
    new_id,
)
from ispbench.domain.clock import format_utc, parse_utc, utc_now
from ispbench.egress import Link, through
from ispbench.i18n import N_, tr, trn
from ispbench.netinfo import NetContext
from ispbench.runner.connections import ALL, AUTO, pick
from ispbench.runner.toolkit import Toolkit
from ispbench.storage import Database

NETWORK_WAIT_S = 90.0
"""A computer that just woke up takes a while to get back on the Wi-Fi."""
QUEUE_WAIT_S = 30 * 60.0
"""One run at a time on the computer: a scheduled one waits in line for this long."""
SKIPS_BEFORE_NOTICE = 3
ASKED = (SkipReason.PAUSED, SkipReason.BATTERY)
"""Skips the person asked for: no notice about them."""


def _now() -> datetime:
    return datetime.now().astimezone()


def mlab_tests_today(db: Database, now: datetime | None = None) -> int:
    """Speed tests the campaigns of this computer already made with M-Lab today, whichever the
    campaign: its limit is of the computer."""
    midnight = (now or _now()).astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return db.campaigns.speed_tests_since(format_utc(midnight), "ndt7")


def used_this_month(db: Database, now: datetime | None = None) -> float:
    """Megabytes the speed tests took from the internet this month, by hand or by a campaign."""
    return db.runs.speed_bytes_since(format_utc(courtesy.month_start(now or _now()))) / 1e6


FOLLOWED_S = 120
"""A game or a meeting writes itself down every minute: silent for longer, it is over."""


def usage_text(used_mb: float, limit_gb: float = 0.0) -> str:
    """What the tests took from the internet this month, and how much of the limit it is."""
    used = textfmt.megabytes(used_mb)
    if not limit_gb:
        return tr("Os testes de velocidade usaram {used} de internet neste mês.").format(used=used)
    text = tr("Os testes de velocidade usaram {used} de internet neste mês, do limite de {limit}.")
    if used_mb >= limit_gb * 1000:
        text += " " + tr("Até o mês virar, as campanhas medem só a latência.")
    return text.format(used=used, limit=f"{textfmt.number(limit_gb, 0)} GB")


def why_no_speed(
    db: Database,
    config: Config,
    campaign: Campaign,
    scenario: Scenario,
    now: datetime,
    *,
    provider: str,
    links: int,
    metered: bool | None,
    on_battery: bool | None,
) -> NoSpeed | None:
    """Why the run about to start leaves the speed out, though it was its turn."""
    if provider == "ndt7" and mlab_tests_today(db, now) >= plan.MLAB_PER_DAY:
        return NoSpeed.PROVIDER_LIMIT  # another campaign used what M-Lab allows
    one = estimate(
        db, scenario, profile=campaign.profile, speed_tests_per_day=1, days=1, provider=provider
    )
    return courtesy.why_no_speed(
        config,
        now,
        used_mb=used_this_month(db, now) if config.monthly_limit_gb else 0.0,
        test_mb=one.per_day_mb * links if one is not None else None,
        metered=metered,
        on_battery=on_battery,
        following=db.sessions.going_on(format_utc(now - timedelta(seconds=FOLLOWED_S))),
    )


# --- creating, pausing, removing ------------------------------------------------------------------


def run_arguments(campaign_id: str, db_path: Path | None = None) -> list[str]:
    """What the timer passes to ``ispbench run``. The database only when it is not the usual."""
    arguments = ["--campaign", campaign_id, "--progress", "none"]
    if db_path is not None and Path(db_path).resolve() != paths.database_path().resolve():
        arguments += ["--db", str(Path(db_path).resolve())]
    return arguments


def create(
    db: Database,
    scheduler: Scheduler,
    scenario: Scenario,
    *,
    title: str,
    times: Sequence[str],
    days: int | None,
    speed_tests_per_day: int,
    profile: Profile = Profile.STANDARD,
    every_link: bool = False,
    room: str | None = None,
    starts_on: str | None = None,
    db_path: Path | None = None,
) -> Campaign:
    """Save the campaign and hand it to the system. When the system refuses, nothing is kept."""
    now = utc_now()
    campaign = Campaign(
        id=new_id(),
        scenario_id=scenario.id,
        title=title.strip() or scenario.title,
        profile=profile,
        times=tuple(times),
        speed_tests_per_day=speed_tests_per_day,
        starts_on=starts_on or first_useful_day(times).isoformat(),
        days=days,
        every_link=every_link,
        room=room,
        created_at=now,
        updated_at=now,
    )
    db.campaigns.add(campaign)
    try:
        scheduler.install(campaign, run_arguments(campaign.id, db_path))
    except Exception:
        db.campaigns.delete(campaign.id)
        raise
    return campaign


def first_useful_day(times: Sequence[str], now: datetime | None = None) -> date:
    """Today while some time of the day is still to come, else tomorrow."""
    local = (now or _now()).astimezone()
    today = local.date()
    later = any(plan.moment(today, at) > local for at in times)
    return today if later else today + timedelta(days=1)


def edit(
    db: Database,
    scheduler: Scheduler,
    campaign: Campaign,
    *,
    db_path: Path | None = None,
    now: datetime | None = None,
    **changes: Any,
) -> Campaign:
    """Change a campaign without losing what it measured. With other times, or another length, the
    plan counts from now on. When the system refuses, everything stays as it was."""
    moment = now or _now()
    stamp = format_utc(moment)
    changed = replace(campaign, **changes, updated_at=stamp)
    if (changed.times, changed.days) != (campaign.times, campaign.days):
        changed = replace(changed, changed_at=stamp)
    if plan.stage(campaign, moment) is Stage.ENDED:
        changed = replace(changed, active=True)  # made longer, it goes on
    wanted = plan.stage(changed, moment) in (Stage.WAITING, Stage.RUNNING)
    # Taken out first: with other times, the system would think the last one was missed and
    # measure right away.
    scheduler.remove(campaign.id)
    if wanted:
        try:
            scheduler.install(changed, run_arguments(changed.id, db_path))
        except SchedulerError:
            with contextlib.suppress(SchedulerError):
                scheduler.install(campaign, run_arguments(campaign.id, db_path))
            raise
    db.campaigns.update(changed)
    return changed


def pause(db: Database, scheduler: Scheduler, campaign: Campaign) -> Campaign:
    scheduler.remove(campaign.id)
    return _set_active(db, campaign, active=False)


def resume(
    db: Database, scheduler: Scheduler, campaign: Campaign, *, db_path: Path | None = None
) -> Campaign:
    scheduler.install(campaign, run_arguments(campaign.id, db_path))
    for skip in _while_paused(campaign, _now()):
        db.campaigns.add_skip(skip)
    return _set_active(db, campaign, active=True)


def _while_paused(campaign: Campaign, now: datetime) -> list[CampaignSkip]:
    """The moments that passed since the person paused this campaign: they were not missed."""
    if campaign.active:
        return []
    since = parse_utc(campaign.updated_at)
    day, last = since.astimezone().date(), plan.last_day(campaign)
    found = []
    while day <= now.astimezone().date() and (last is None or day <= last):
        for at in campaign.times:
            moment = plan.moment(day, at)
            if since < moment <= now:
                found.append(
                    CampaignSkip(
                        campaign_id=campaign.id, at=format_utc(moment), reason=SkipReason.PAUSED
                    )
                )
        day += timedelta(days=1)
    return found


def _set_active(db: Database, campaign: Campaign, *, active: bool) -> Campaign:
    changed = replace(campaign, active=active, updated_at=utc_now())
    db.campaigns.update(changed)
    return changed


def remove(db: Database, scheduler: Scheduler, campaign: Campaign) -> None:
    """Stop and forget the schedule. What it measured stays in the scenario."""
    scheduler.remove(campaign.id)
    db.campaigns.delete(campaign.id)


def unschedule_all(db: Database, scheduler: Scheduler, scenario_id: str | None = None) -> int:
    """Take this database's campaigns out of the system, before their scenario (or everything) is
    deleted. Returns how many there were."""
    installed = scheduler.installed()
    known = [c.id for c in db.campaigns.list(scenario_id=scenario_id) if c.id in installed]
    for campaign_id in known:
        scheduler.remove(campaign_id)
    return len(known)


def sync(
    db: Database, scheduler: Scheduler, *, now: datetime | None = None, db_path: Path | None = None
) -> list[str]:
    """Make the system agree with the database: put back what is missing (a new computer, a
    restored backup), take out what ended. Timers of campaigns this database does not know are
    left alone: they may belong to another one. Returns the ids changed."""
    moment = now or _now()
    installed = scheduler.installed()
    changed = []
    for campaign in db.campaigns.list():
        wanted = plan.stage(campaign, moment) in (Stage.WAITING, Stage.RUNNING)
        if wanted and campaign.id not in installed:
            scheduler.install(campaign, run_arguments(campaign.id, db_path))
        elif not wanted and campaign.id in installed:
            scheduler.remove(campaign.id)
        else:
            continue
        changed.append(campaign.id)
    return changed


# --- what the screens show ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CampaignInfo:
    campaign: Campaign
    scenario: Scenario
    stage: Stage
    coverage: Coverage
    next_at: datetime | None


def info(db: Database, campaign: Campaign, now: datetime | None = None) -> CampaignInfo:
    moment = now or _now()
    scenario = db.scenarios.get(campaign.scenario_id)
    assert scenario is not None  # noqa: S101 - a foreign key guarantees it
    found = plan.coverage(
        campaign,
        db.campaigns.runs(campaign.id),
        [*db.campaigns.skips(campaign.id), *_while_paused(campaign, moment)],
        moment,
    )
    return CampaignInfo(
        campaign, scenario, plan.stage(campaign, moment), found, plan.next_run(campaign, moment)
    )


def next_time(campaign: Campaign, config: Config, now: datetime | None = None) -> datetime | None:
    """The next measurement, counting with the pause of all of them."""
    moment = now or _now()
    if courtesy.paused(config, moment):
        if config.paused_until == BY_HAND:
            return None
        moment = parse_utc(config.paused_until).astimezone(moment.astimezone().tzinfo)
    return plan.next_run(campaign, moment)


STAGE_TEXT = {
    Stage.WAITING: N_("Começa em breve"),
    Stage.RUNNING: N_("Em andamento"),
    Stage.PAUSED: N_("Pausada"),
    Stage.ENDED: N_("Terminada"),
}


def progress_text(item: CampaignInfo) -> str:
    """``23 de 35 medições``, or without an end ``23 medições``."""
    done, planned = item.coverage.done, item.coverage.planned
    if planned is None:
        return trn("{n} medição", "{n} medições", done).format(n=done)
    return tr("{done} de {planned} medições").format(done=done, planned=planned)


def estimate(
    db: Database,
    scenario: Scenario,
    *,
    profile: Profile,
    speed_tests_per_day: int,
    days: int | None,
    links: int = 1,
    provider: str = "cloudflare",
) -> DataUse | None:
    """From what the scenario measured lately, else from its plan. ``links``: how many
    connections are measured each time."""
    from ispbench.services import measured

    recent = [m.metrics for m in measured(db, scenario_id=scenario.id, limit=20)]
    downloads = [v for m in recent if (v := m.download_mbps) is not None]
    uploads = [v for m in recent if (v := m.upload_mbps) is not None]
    return plan.data_use(
        profile=profile,
        speed_tests_per_day=plan.speed_tests(speed_tests_per_day, provider, links) * links,
        days=days,
        down_mbps=max(downloads, default=scenario.plan_down_mbps),
        up_mbps=max(uploads, default=scenario.plan_up_mbps),
        provider=provider,
    )


def speed_limit_text(wanted: int, provider: str, links: int = 1) -> str | None:
    """Why fewer speed tests than asked, when the provider has a limit."""
    if plan.speed_tests(wanted, provider, links) == wanted:
        return None
    return tr(
        "O M-Lab pede no máximo {n} testes automáticos por dia, então as outras medições não "
        "medem a velocidade. Para medir mais vezes, escolha a Cloudflare em Configurações."
    ).format(n=plan.MLAB_PER_DAY)


def data_text(use: DataUse | None) -> str:
    """What the campaign takes from the internet. "Uses 3 GB a day" alone was read as disk space."""
    if use is None:
        return tr(
            "O tráfego de internet depende da velocidade; ele aparece depois da primeira medição."
        )
    if use.per_day_mb == 0:
        return tr("Quase não gasta internet: sem teste de velocidade.")
    day = textfmt.megabytes(use.per_day_mb)
    if use.total_mb is None:
        traffic = tr("Tráfego de internet: cerca de {day} por dia.").format(day=day)
    else:
        traffic = tr("Tráfego de internet: cerca de {day} por dia, {total} no total.").format(
            day=day, total=textfmt.megabytes(use.total_mb)
        )
    kept = tr("O que o teste de velocidade baixa é descartado e não ocupa espaço no disco.")
    return f"{traffic} {kept}"


# --- when a timer fires ---------------------------------------------------------------------------


def wait_for_network(
    collect: Callable[[], NetContext],
    *,
    wait_s: float = NETWORK_WAIT_S,
    step_s: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> NetContext:
    """The network as it is, or as it becomes within ``wait_s`` when there is none yet."""
    context = collect()
    waited = 0.0
    while not context.connected and waited < wait_s:
        sleep(step_s)
        waited += step_s
        context = collect()
    return context


def reason_to_skip(db: Database, scenario: Scenario, context: NetContext) -> SkipReason | None:
    """A scheduled run that would measure something else is worse than none: at the office, a
    notebook would fill the campaign of the house with the office's internet.

    No internet is not a reason: with the computer on its network, that is exactly what a
    campaign is there to record."""
    if not context.connected:
        return SkipReason.NO_NETWORK
    kinds = (Medium.ETHERNET, Medium.WIFI, Medium.CELLULAR)
    both_known = scenario.medium in kinds and context.iface_kind in kinds
    if both_known and scenario.medium is not context.iface_kind:
        return SkipReason.OTHER_MEDIUM
    network = context.wifi.ssid if context.wifi is not None else None
    known = db.runs.networks(scenario.id) if network else set()
    if known and network not in known:
        return SkipReason.OTHER_NETWORK
    return None


def links_to_measure(
    db: Database, campaign: Campaign, scenario: Scenario, toolkit: Toolkit, context: NetContext
) -> tuple[list[Link | None], SkipReason | None]:
    """By which connections to measure now, or why not to. With several on, each one answers for
    itself: the cable of the house counts even when the Wi-Fi is on another network."""
    chosen = pick(
        toolkit.links(), scenario, ALL if campaign.every_link and not scenario.only_one_medium
        else AUTO
    )  # fmt: skip
    kept, reasons = [], []
    for link in chosen:
        if link is None:
            here = context
        else:
            with through(link):
                here = toolkit.context()
        reason = reason_to_skip(db, scenario, here)
        if reason is None:
            kept.append(link)
        else:
            reasons.append(reason)
    return kept, None if kept else reasons[0]


@dataclass(frozen=True, slots=True)
class Message:
    title: str
    text: str
    problem: bool = False


def record_skip(db: Database, campaign: Campaign, reason: SkipReason) -> Message | None:
    """Note the skip; a message when it keeps happening: the person can fix it."""
    db.campaigns.add_skip(
        CampaignSkip(campaign_id=campaign.id, at=format_utc(_now()), reason=reason)
    )
    if reason in ASKED:
        return None
    runs = db.campaigns.runs(campaign.id)
    last_run = runs[-1][1] if runs else ""
    row = [s for s in db.campaigns.skips(campaign.id) if s.at > last_run and s.reason not in ASKED]
    if len(row) != SKIPS_BEFORE_NOTICE:
        return None
    return Message(
        tr("A campanha “{title}” está pulando medições").format(title=campaign.title),
        tr("Nas últimas {n} vezes, {reason}.").format(
            n=len(row), reason=tr(plan.SKIP_TEXT[reason])
        ),
        problem=True,
    )


def message_after(db: Database, campaign: Campaign, bundles: Sequence[RunBundle]) -> Message:
    """What to tell at the end of a scheduled run: the end of the campaign, else a problem, else
    the numbers. Of several connections, the one in trouble speaks first."""
    bundle = min(bundles, key=lambda b: (b.run.status is not RunStatus.FAILED, b.run.started_at))
    metrics = run_metrics(bundle)
    if plan.next_run(campaign, _now()) is None:
        item = info(db, campaign)
        return Message(
            tr("A campanha “{title}” terminou").format(title=campaign.title),
            tr("{progress}. Abra o ISP Bench para ver a conclusão.").format(
                progress=progress_text(item)
            ),
        )
    if bundle.run.status is RunStatus.FAILED:
        return Message(
            tr("A internet não respondeu"),
            tr("A medição das {time} ficou registrada como falha.").format(
                time=textfmt.clock(metrics.local_time)
            ),
            problem=True,
        )
    slow = next((b.run for b in bundles if is_below(b.run)), None)
    if slow is not None:
        return Message(
            tr("O cabo está mais lento do que pode"),
            tr(
                "A porta de rede está a {speed}, e aqui já foi mais rápida. Costuma ser um cabo, "
                "um conector ou uma porta com defeito."
            ).format(speed=textfmt.link(slow.link_mbps)),
            problem=True,
        )
    if metrics.outages:
        return Message(
            trn(
                "{n} queda durante a medição", "{n} quedas durante a medição", metrics.outages
            ).format(n=metrics.outages),
            tr("A internet ficou {time} sem responder.").format(
                time=textfmt.seconds(metrics.outage_s)
            ),
            problem=True,
        )
    numbers = [textfmt.ms(metrics.latency_ms)]
    if metrics.download_mbps is not None:
        numbers.insert(0, textfmt.mbps(metrics.download_mbps))
    return Message(tr("Medição pronta"), f"{campaign.title}: " + " · ".join(numbers))
