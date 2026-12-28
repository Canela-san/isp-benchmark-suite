"""The plan of a campaign and how much of it was done (docs/plano/03-metodologia.md, 3.11).

Everything here takes the current moment as an argument and touches neither the system nor the
database, so a week of campaign is tested in a millisecond.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from enum import StrEnum

from ispbench.domain import Campaign, CampaignSkip, Profile, RunStatus, SkipReason
from ispbench.domain.clock import parse_utc
from ispbench.i18n import N_, tr, trn
from ispbench.runner.profiles import PROFILES, ProfileSpec

RANDOM_DELAY = timedelta(minutes=15)
"""Each run starts up to this late, by lot: never always in the same minute as someone else's
backup or the TV news."""
GRACE = timedelta(minutes=60)
"""How long after its time a moment still counts as on its way: the lot, the wait for another run
and the run itself."""
EARLY = timedelta(minutes=1)
WINDOW_DAYS = 31
"""How many days the coverage map shows of a campaign without an end."""
MAX_TIMES = 48
"""One every half hour. It is also the most triggers a task of Windows takes."""
SHORTEST = 30
"""Minutes between two runs: room for the lot, the wait for the network and two connections."""


def every(minutes: int) -> tuple[str, ...]:
    """The times of a whole day, from midnight on, this far apart."""
    return tuple(f"{at // 60:02d}:{at % 60:02d}" for at in range(0, 24 * 60, minutes))


TIMES: dict[int, tuple[str, ...]] = {
    1: ("21:00",),
    2: ("14:00", "21:00"),
    3: ("09:00", "15:00", "21:00"),
    4: ("04:00", "10:00", "16:00", "21:00"),
    5: ("04:00", "10:00", "15:00", "19:30", "21:30"),
    6: ("04:00", "09:00", "13:00", "17:00", "19:30", "21:30"),
    8: ("02:00", "06:00", "10:00", "13:00", "16:00", "19:00", "20:30", "22:00"),
    12: every(120),
    24: every(60),
    48: every(30),
}
"""Times for each number of runs a day: every period from four on, more of them at the peak
(19h to 23h), when an overloaded ISP shows."""


@dataclass(frozen=True, slots=True)
class Template:
    id: str
    title: str
    detail: str
    times: tuple[str, ...]
    days: int | None
    speed_tests_per_day: int


TEMPLATES: tuple[Template, ...] = (
    Template(
        "week",
        N_("Uma semana"),
        N_("5 medições por dia, em todos os períodos. O bastante para um veredicto firme."),
        TIMES[5],
        7,
        5,
    ),
    Template(
        "hourly",
        N_("De hora em hora"),
        N_("24 medições por dia, de madrugada também, por uma semana. Mostra cada hora do dia."),
        TIMES[24],
        7,
        8,
    ),
    Template(
        "half-hour",
        N_("A cada 30 minutos"),
        N_("48 medições por dia, por uma semana. O retrato mais detalhado do dia."),
        TIMES[48],
        7,
        8,
    ),
    Template(
        "month",
        N_("Um mês"),
        N_("3 medições por dia. Mostra quais dias e horários são os piores."),
        TIMES[3],
        30,
        2,
    ),
    Template(
        "peak",
        N_("Só o horário de pico"),
        N_("4 medições por noite, das 19h às 23h, por duas semanas."),
        ("19:00", "20:15", "21:30", "22:45"),
        14,
        2,
    ),
)


def template(template_id: str) -> Template:
    for item in TEMPLATES:
        if item.id == template_id:
            return item
    raise KeyError(template_id)


_EVERY = re.compile(r"(?:a cada|every)\s+(\d{1,4})?\s*(m|min\w*|h|hora?s?|hours?)\.?")


def parse_times(text: str) -> tuple[str, ...]:
    """``8, 13h30 21:00`` becomes ``("08:00", "13:30", "21:00")``: sorted, without repetition.
    ``a cada 30 min`` and ``a cada hora`` stand for the whole day. Raises ``ValueError`` with the
    piece that is not a time."""
    if (regular := _EVERY.fullmatch(text.strip().casefold())) is not None:
        minutes = int(regular[1] or 1) * (1 if regular[2].startswith("m") else 60)
        if not 1 <= minutes <= 24 * 60:
            raise ValueError(text.strip())
        return every(minutes)
    found = set()
    for piece in re.split(r"[\s,;]+", text.strip()):
        if not piece:
            continue
        match = re.fullmatch(r"(\d{1,2})(?:[:hH](\d{2})?)?", piece)
        hour, minute = (int(match[1]), int(match[2] or 0)) if match else (99, 0)
        if hour > 23 or minute > 59:
            raise ValueError(piece)
        found.add(f"{hour:02d}:{minute:02d}")
    return tuple(sorted(found))


def times_text(times: Sequence[str]) -> str:
    """The times as someone would write them: ``a cada hora`` instead of 24 of them."""
    if len(times) >= 12 and 24 * 60 % len(times) == 0:
        minutes = 24 * 60 // len(times)
        if tuple(times) == every(minutes):
            if minutes == 60:
                return tr("a cada hora")
            if minutes % 60 == 0:
                return tr("a cada {n} horas").format(n=minutes // 60)
            return tr("a cada {n} min").format(n=minutes)
    return ", ".join(times)


def often_text(times: Sequence[str]) -> str:
    """How often, for a title: ``a cada 30 min``, ``4 vezes por noite``, ``5 vezes por dia``."""
    count = len(times)
    if (regular := times_text(times)) != ", ".join(times):
        return regular
    if count > 1 and times[0] >= "18:00":
        return tr("{n} vezes por noite").format(n=count)
    return trn("{n} vez por dia", "{n} vezes por dia", count).format(n=count)


# --- the calendar ---------------------------------------------------------------------------------


def first_day(campaign: Campaign) -> date:
    return date.fromisoformat(campaign.starts_on)


def last_day(campaign: Campaign) -> date | None:
    if campaign.days is None:
        return None
    return first_day(campaign) + timedelta(days=campaign.days - 1)


def moment(day: date, at: str) -> datetime:
    """A local time of a day, with this computer's zone."""
    return datetime.combine(day, time.fromisoformat(at)).astimezone()


def planned_runs(campaign: Campaign) -> int | None:
    return None if campaign.days is None else campaign.days * len(campaign.times)


class Stage(StrEnum):
    WAITING = "waiting"
    """The first day has not come."""
    RUNNING = "running"
    PAUSED = "paused"
    ENDED = "ended"


def stage(campaign: Campaign, now: datetime) -> Stage:
    last = last_day(campaign)
    if last is not None and now.astimezone() > moment(last, campaign.times[-1]) + GRACE:
        return Stage.ENDED
    if not campaign.active:
        return Stage.PAUSED
    return Stage.WAITING if now.astimezone().date() < first_day(campaign) else Stage.RUNNING


def next_run(campaign: Campaign, now: datetime) -> datetime | None:
    if stage(campaign, now) not in (Stage.WAITING, Stage.RUNNING):
        return None
    local = now.astimezone()
    day, last = max(local.date(), first_day(campaign)), last_day(campaign)
    for offset in range(2):
        current = day + timedelta(days=offset)
        if last is not None and current > last:
            return None
        for at in campaign.times:
            found = moment(current, at)
            if found > local:
                return found
    return None


# --- the speed test, which spends the data --------------------------------------------------------


MLAB_PER_DAY = 4
"""What M-Lab's acceptable use policy asks of a program that tests by itself
(https://www.measurementlab.net/aup/). Past 40 in a day it stops answering."""


def most_speed_tests(provider: str, links: int = 1) -> int | None:
    """How many of the day's runs may measure the speed. ``None``: as many as wanted."""
    return max(1, MLAB_PER_DAY // max(1, links)) if provider == "ndt7" else None


def speed_tests(wanted: int, provider: str, links: int = 1) -> int:
    most = most_speed_tests(provider, links)
    return wanted if most is None else min(wanted, most)


def with_speed(campaign: Campaign, day: date, index: int, wanted: int | None = None) -> bool:
    """Whether the ``index``-th run of ``day`` measures the speed.

    Exactly ``wanted`` a day (what the campaign asks, when not said), spread, and moving one place
    every day: at the end of the campaign every time of the day had its speed measured."""
    count = len(campaign.times)
    wanted = campaign.speed_tests_per_day if wanted is None else wanted
    shift = (day - first_day(campaign)).days
    return (index + shift) * wanted % count < wanted


def current_index(campaign: Campaign, now: datetime) -> tuple[date, int]:
    """The moment a timer firing now stands for: the last one that came. It may be yesterday's,
    when the computer was off and woke up before today's first."""
    local = now.astimezone() + EARLY
    for offset in range(2):
        day = local.date() - timedelta(days=offset)
        passed = [i for i, at in enumerate(campaign.times) if moment(day, at) <= local]
        if passed:
            return day, passed[-1]
    return local.date(), 0


def spec_for(
    campaign: Campaign, now: datetime, provider: str = "cloudflare", links: int = 1
) -> ProfileSpec:
    """The profile of the run that starts now, without the speed test when it is not its turn."""
    spec = PROFILES[campaign.profile]
    day, index = current_index(campaign, now)
    wanted = speed_tests(campaign.speed_tests_per_day, provider, links)
    return spec if with_speed(campaign, day, index, wanted) else replace(spec, speed_s=None)


NDT7_S = 10.0
"""M-Lab ends each direction after about this long, whatever the profile asks."""


@dataclass(frozen=True, slots=True)
class DataUse:
    per_day_mb: float
    total_mb: float | None
    """``None`` for a campaign without an end."""


def data_use(
    *,
    profile: Profile,
    speed_tests_per_day: int,
    days: int | None,
    down_mbps: float | None,
    up_mbps: float | None,
    provider: str = "cloudflare",
) -> DataUse | None:
    """How much the speed tests transfer, from the speed of this connection. ``None`` when no
    speed is known yet: a guess here could cost someone's data plan."""
    if speed_tests_per_day == 0:
        return DataUse(0.0, None if days is None else 0.0)
    if not down_mbps:
        return None
    seconds = PROFILES[profile].speed_s or 0.0
    if provider == "ndt7":
        seconds = min(seconds, NDT7_S)
    one = (down_mbps + (up_mbps or 0.0)) * seconds / 8
    per_day = one * speed_tests_per_day
    return DataUse(per_day, None if days is None else per_day * days)


# --- what was done --------------------------------------------------------------------------------


class SlotState(StrEnum):
    DONE = "done"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"
    MISSED = "missed"
    """Came and went without a run: the computer was off, or nobody was signed in."""
    PENDING = "pending"
    """Being measured, or about to."""
    FUTURE = "future"


STATE_TEXT = {
    SlotState.DONE: N_("medida"),
    SlotState.PARTIAL: N_("medida em parte"),
    SlotState.FAILED: N_("falhou"),
    SlotState.SKIPPED: N_("pulada"),
    SlotState.MISSED: N_("perdida: o computador estava desligado"),
    SlotState.PENDING: N_("a caminho"),
    SlotState.FUTURE: N_("ainda não chegou"),
}
SKIP_TEXT = {
    SkipReason.NO_NETWORK: N_("o computador estava sem rede"),
    SkipReason.OTHER_NETWORK: N_("o computador estava em outra rede Wi-Fi"),
    SkipReason.OTHER_MEDIUM: N_("o computador não estava na conexão deste cenário"),
    SkipReason.BUSY: N_("outra medição ocupou o computador"),
    SkipReason.PAUSED: N_("você pausou as campanhas"),
    SkipReason.BATTERY: N_("o computador estava na bateria"),
}
_STATE_OF_RUN = {
    RunStatus.OK: SlotState.DONE,
    RunStatus.PARTIAL: SlotState.PARTIAL,
    RunStatus.FAILED: SlotState.FAILED,
    RunStatus.CANCELLED: SlotState.PARTIAL,
}
_BEST_FIRST = (SlotState.DONE, SlotState.PARTIAL, SlotState.FAILED, SlotState.SKIPPED)
MEASURED = (SlotState.DONE, SlotState.PARTIAL, SlotState.FAILED)
"""A failed run is a measurement too: the internet was tried and did not answer."""


@dataclass(frozen=True, slots=True)
class Slot:
    day: date
    time: str
    state: SlotState
    run_id: str | None = None
    reason: SkipReason | None = None

    def describe(self) -> str:
        text = tr(STATE_TEXT[self.state])
        if self.reason is not None:
            text += ": " + tr(SKIP_TEXT[self.reason])
        return text


@dataclass(frozen=True, slots=True)
class Coverage:
    days: tuple[date, ...]
    times: tuple[str, ...]
    slots: dict[tuple[date, str], Slot]
    """Without the moments before the campaign was created."""
    done: int
    """Measured since the start, even outside the days shown."""
    due: int
    """Moments that already came."""
    planned: int | None
    """``None`` without an end."""

    @property
    def missed(self) -> int:
        return sum(s.state is SlotState.MISSED for s in self.slots.values())

    @property
    def skipped(self) -> int:
        return sum(s.state is SlotState.SKIPPED for s in self.slots.values())


def coverage(
    campaign: Campaign,
    runs: Iterable[tuple[str, str, RunStatus]],
    skips: Sequence[CampaignSkip],
    now: datetime,
) -> Coverage:
    """Each planned moment and what became of it.

    A run belongs to the last moment before it: started late because the computer was off, it still
    stands for the time it replaces."""
    local = now.astimezone()
    start, last = first_day(campaign), last_day(campaign)
    if last is None:
        until = local.date()
        since = max(start, until - timedelta(days=WINDOW_DAYS - 1))
    else:
        since, until = start, last
    days = tuple(since + timedelta(days=n) for n in range(max(1, (until - since).days + 1)))
    keys = [(day, at) for day in days for at in campaign.times]
    moments = [moment(day, at) - EARLY for day, at in keys]
    found: dict[tuple[date, str], Slot] = {}

    def settle(when: str, state: SlotState, run_id: str | None, reason: SkipReason | None) -> None:
        index = bisect_right(moments, parse_utc(when).astimezone()) - 1
        if index < 0:
            return
        key = keys[index]
        current = found.get(key)
        if current is None or _BEST_FIRST.index(state) < _BEST_FIRST.index(current.state):
            found[key] = Slot(key[0], key[1], state, run_id, reason)

    measured = []
    for run_id, started_at, status in runs:
        index = bisect_right(moments, parse_utc(started_at).astimezone()) - 1
        measured.append(moments[index] + EARLY if index >= 0 else moments[0] - EARLY)
        settle(started_at, _STATE_OF_RUN[status], run_id, None)
    for skip in skips:
        settle(skip.at, SlotState.SKIPPED, None, skip.reason)
    # Before the campaign was created, or had its times changed, only what was measured counts: a
    # time that was not in the plan was not missed.
    since_plan = parse_utc(campaign.changed_at or campaign.created_at).astimezone()
    before = sum(at < since_plan for at in measured)
    due = before
    planned = None if last is None else before
    for index, key in enumerate(keys):
        at = moments[index] + EARLY
        if at < since_plan:
            continue
        if planned is not None:
            planned += 1
        if at <= local:
            due += 1
        if key in found:
            continue
        following = moments[index + 1] if index + 1 < len(moments) else None
        if at > local:
            state = SlotState.FUTURE
        elif local < at + GRACE and (following is None or local < following):
            # Once the next time comes, whatever starts stands for that one.
            state = SlotState.PENDING
        else:
            state = SlotState.MISSED
        found[key] = Slot(key[0], key[1], state)
    return Coverage(days, campaign.times, found, len(measured), due, planned)
