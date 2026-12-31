"""When a campaign should hold back: the app measures the internet of someone who is using it
(docs/plano/13-conforto-e-beleza.md, 13.3).

Two kinds of answer. A pause, or waiting for the charger, skips the moment. The rest only leaves
the speed test out, which is what spends data and gets in the way: latency, loss and DNS are always
measured, so the busy hours never vanish from the data.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, time, timedelta
from enum import StrEnum

from ispbench.config import BY_HAND, Config
from ispbench.domain import SkipReason
from ispbench.domain.clock import format_utc, parse_utc
from ispbench.i18n import N_, tr
from ispbench.textfmt import number, soon

PATIENCE_S = 300.0
"""How long a speed test waits for someone to finish using the network."""


class NoSpeed(StrEnum):
    """Why a scheduled run left the speed test out (``run.context["no_speed"]``)."""

    BUSY = "busy"
    QUIET_HOURS = "quiet_hours"
    MONTHLY_LIMIT = "monthly_limit"
    METERED = "metered"
    BATTERY = "battery"
    PROVIDER_LIMIT = "provider_limit"
    FOLLOWING = "following"


NO_SPEED_TEXT = {
    NoSpeed.BUSY: N_("Sem teste de velocidade: o computador estava usando a internet."),
    NoSpeed.QUIET_HOURS: N_("Sem teste de velocidade: é um horário em que você não quer testes."),
    NoSpeed.MONTHLY_LIMIT: N_(
        "Sem teste de velocidade: ele passaria do limite de internet do mês."
    ),
    NoSpeed.METERED: N_("Sem teste de velocidade: a conexão é limitada, como a de um celular."),
    NoSpeed.BATTERY: N_("Sem teste de velocidade: o computador estava na bateria."),
    NoSpeed.PROVIDER_LIMIT: N_(
        "Sem teste de velocidade: o M-Lab já tinha feito os testes automáticos do dia."
    ),
    NoSpeed.FOLLOWING: N_("Sem teste de velocidade: você estava jogando ou numa reunião."),
}


def no_speed_text(context: object) -> str | None:
    """The sentence for a run, from its context."""
    found = context.get("no_speed") if isinstance(context, Mapping) else None
    reason = found.get("reason") if isinstance(found, Mapping) else None
    return tr(NO_SPEED_TEXT[NoSpeed(reason)]) if reason in set(NoSpeed) else None


# --- the pause ------------------------------------------------------------------------------------


def until_tomorrow(now: datetime) -> str:
    """Six in the morning: whoever says "until tomorrow" at one in the morning means after sleep."""
    local = now.astimezone()
    day = local.date() + timedelta(days=0 if local.hour < 4 else 1)
    return format_utc(datetime.combine(day, time(6)).astimezone())


def for_hours(now: datetime, hours: float) -> str:
    return format_utc(now + timedelta(hours=hours))


def paused(config: Config, now: datetime) -> bool:
    until = config.paused_until
    if not until:
        return False
    if until == BY_HAND:
        return True
    try:
        return now < parse_utc(until)
    except ValueError:
        return False


def pause_text(config: Config, now: datetime) -> str | None:
    """``Pausadas até hoje às 15:30``, or nothing when they are not."""
    if not paused(config, now):
        return None
    if config.paused_until == BY_HAND:
        return tr("Pausadas até você voltar")
    until = parse_utc(config.paused_until).astimezone(now.astimezone().tzinfo)
    return tr("Pausadas até {when}").format(when=soon(until, now.astimezone()))


# --- the speed test -------------------------------------------------------------------------------


def in_quiet_hours(config: Config, now: datetime) -> bool:
    """Whether the speed must not be tested now. From 22:00 to 07:00 goes through midnight, and
    then the day is the one it started on."""
    if config.quiet_days == "none" or config.quiet_from == config.quiet_to:
        return False
    local = now.astimezone()
    start, end = time.fromisoformat(config.quiet_from), time.fromisoformat(config.quiet_to)
    clock, day = local.time().replace(tzinfo=None), local.date()
    if start < end:
        inside = start <= clock < end
    else:
        inside = clock >= start or clock < end
        if clock < end:
            day -= timedelta(days=1)
    return inside and (config.quiet_days == "every" or day.weekday() < 5)


def month_start(now: datetime) -> datetime:
    return now.astimezone().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def why_not_now(config: Config, now: datetime, *, on_battery: bool | None) -> SkipReason | None:
    """Why this moment is not measured at all."""
    if paused(config, now):
        return SkipReason.PAUSED
    if config.battery == "wait" and on_battery:
        return SkipReason.BATTERY
    return None


def why_no_speed(
    config: Config,
    now: datetime,
    *,
    used_mb: float,
    test_mb: float | None,
    metered: bool | None,
    on_battery: bool | None,
    following: bool = False,
) -> NoSpeed | None:
    """Why this moment is measured without the speed. ``test_mb``: what one test should spend;
    ``following``: a game or a meeting is going on (``ispbench.follow``)."""
    if following:
        return NoSpeed.FOLLOWING
    if metered and not config.speed_on_metered:
        return NoSpeed.METERED
    if config.battery == "latency" and on_battery:
        return NoSpeed.BATTERY
    if in_quiet_hours(config, now):
        return NoSpeed.QUIET_HOURS
    if config.monthly_limit_gb and used_mb + (test_mb or 0.0) > config.monthly_limit_gb * 1000:
        return NoSpeed.MONTHLY_LIMIT
    return None


def rules_text(config: Config) -> list[str]:
    """The rules in force, one sentence each."""
    rules = []
    if config.wait_when_busy:
        rules.append(tr("Espera a rede ficar livre antes do teste de velocidade."))
    if config.quiet_days != "none":
        text = (
            tr("Sem teste de velocidade das {start} às {end}, nos dias úteis.")
            if config.quiet_days == "weekdays"
            else tr("Sem teste de velocidade das {start} às {end}.")
        )
        rules.append(text.format(start=config.quiet_from, end=config.quiet_to))
    if config.monthly_limit_gb:
        rules.append(
            tr("Até {gb} GB por mês em testes de velocidade.").format(
                gb=number(config.monthly_limit_gb, 0)
            )
        )
    if config.battery == "latency":
        rules.append(tr("Na bateria, mede só a latência."))
    elif config.battery == "wait":
        rules.append(tr("Na bateria, espera a tomada."))
    if config.speed_on_metered:
        rules.append(tr("Testa a velocidade também na internet do celular."))
    return rules
