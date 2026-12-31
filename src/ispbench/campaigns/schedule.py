"""The system's own scheduler, at the user's level: nothing of ours stays running between two
measurements, and nothing needs the administrator (docs/adr/0007).

- **Linux:** a timer of the user's systemd per campaign, in ``~/.config/systemd/user``.
- **Windows:** a task per campaign in the Task Scheduler.

Both run what was missed as soon as the computer is back, and start each run up to 15 minutes late,
by lot.
"""

from __future__ import annotations

import csv
import getpass
import io
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Protocol
from xml.sax.saxutils import escape

from ispbench.campaigns.plan import RANDOM_DELAY
from ispbench.domain import Campaign
from ispbench.i18n import tr
from ispbench.launch import scheduled_command

UNIT_PREFIX = "ispbench-campaign-"
TASK_PREFIX = "ISPBench-campaign-"
LIMIT_HOURS = 2
"""A run that takes longer than this is stuck."""


class SchedulerError(RuntimeError):
    """The system refused the schedule, or has no scheduler. The message is for the person."""


class Scheduler(Protocol):
    name: str

    def install(self, campaign: Campaign, arguments: Sequence[str]) -> None:
        """Create or replace the schedule of ``campaign``. ``arguments`` go after ``run``."""
        ...

    def remove(self, campaign_id: str) -> None:
        """Forget it; not an error when there was none."""
        ...

    def installed(self) -> set[str]:
        """Ids of the campaigns the system knows."""
        ...


Run = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


def run_tool(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # only Windows has it
    try:
        return subprocess.run(  # noqa: S603 - fixed programs, our own arguments
            list(argv),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            check=False,
            creationflags=flags,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SchedulerError(f"{argv[0]}: {exc}") from exc


def checked(run: Run, argv: Sequence[str]) -> str:
    done = run(argv)
    if done.returncode != 0:
        reason = (done.stderr or done.stdout).strip().splitlines()
        raise SchedulerError(
            reason[-1]
            if reason
            else tr("{program}: código {returncode}").format(
                program=argv[0], returncode=done.returncode
            )
        )
    return done.stdout


# --- Linux ----------------------------------------------------------------------------------------


def systemd_quote(text: str) -> str:
    """One argument of ``ExecStart``: quoted, with systemd's own expansions turned off."""
    for old, new in (("\\", "\\\\"), ('"', '\\"'), ("%", "%%"), ("$", "$$")):
        text = text.replace(old, new)
    return f'"{text}"'


def one_line(text: str) -> str:
    return " ".join(text.split()).replace("%", "%%")


class SystemdScheduler:
    name = "systemd"

    def __init__(self, folder: Path | None = None, run: Run = run_tool) -> None:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        self.folder = folder or Path(base) / "systemd" / "user"
        self._run = run

    def _paths(self, campaign_id: str) -> tuple[Path, Path]:
        stem = UNIT_PREFIX + campaign_id
        return self.folder / f"{stem}.timer", self.folder / f"{stem}.service"

    def service_unit(self, campaign: Campaign, command: Sequence[str]) -> str:
        data_dir = os.environ.get("ISPBENCH_DATA_DIR", "").strip()
        environment = (
            [f"Environment={systemd_quote(f'ISPBENCH_DATA_DIR={data_dir}')}"] if data_dir else []
        )
        return "\n".join(
            [
                "# Written by ISP Bench; it is replaced and removed by the app.",
                "[Unit]",
                f"Description=ISP Bench: {one_line(campaign.title)}",
                # If the app is uninstalled, the timer goes quiet instead of failing every day.
                f"ConditionFileIsExecutable={one_line(command[0])}",
                "",
                "[Service]",
                "Type=oneshot",
                *environment,
                "ExecStart=" + " ".join(systemd_quote(part) for part in command),
                f"TimeoutStartSec={LIMIT_HOURS}h",
                "",
            ]
        )

    def timer_unit(self, campaign: Campaign) -> str:
        return "\n".join(
            [
                "# Written by ISP Bench; it is replaced and removed by the app.",
                "[Unit]",
                f"Description=ISP Bench: {one_line(campaign.title)}",
                "",
                "[Timer]",
                *(f"OnCalendar=*-*-* {at}:00" for at in campaign.times),
                f"RandomizedDelaySec={int(RANDOM_DELAY.total_seconds())}",
                # Computer off or asleep at the time: once, as soon as it is back.
                "Persistent=true",
                "",
                "[Install]",
                "WantedBy=timers.target",
                "",
            ]
        )

    def install(self, campaign: Campaign, arguments: Sequence[str]) -> None:
        timer, service = self._paths(campaign.id)
        self.folder.mkdir(parents=True, exist_ok=True)
        service.write_text(
            self.service_unit(campaign, [*scheduled_command(), *arguments]), encoding="utf-8"
        )
        timer.write_text(self.timer_unit(campaign), encoding="utf-8")
        self._sweep()
        try:
            checked(self._run, ["systemctl", "--user", "daemon-reload"])
            checked(self._run, ["systemctl", "--user", "enable", timer.name])
            checked(self._run, ["systemctl", "--user", "restart", timer.name])
        except SchedulerError:
            self.remove(campaign.id)
            raise

    def remove(self, campaign_id: str) -> None:
        timer, service = self._paths(campaign_id)
        if not timer.exists() and not service.exists():
            return
        self._run(["systemctl", "--user", "disable", "--now", timer.name])
        # Forget when it last ran, or a resumed campaign would start by catching up on the pause.
        self._run(["systemctl", "--user", "clean", "--what=state", timer.name])
        timer.unlink(missing_ok=True)
        self._sweep()
        self._run(["systemctl", "--user", "daemon-reload"])

    def _sweep(self) -> None:
        """Drop the services left without a timer, except one that is measuring now: without its
        file, systemd would end it in the middle. That one goes the next time."""
        for service in self.folder.glob(f"{UNIT_PREFIX}*.service"):
            if service.with_suffix(".timer").exists():
                continue
            state = self._run(["systemctl", "--user", "is-active", service.name]).stdout.strip()
            if state not in ("active", "activating"):
                service.unlink(missing_ok=True)

    def installed(self) -> set[str]:
        if not self.folder.is_dir():
            return set()
        return {
            path.stem.removeprefix(UNIT_PREFIX)
            for path in self.folder.glob(f"{UNIT_PREFIX}*.timer")
        }


# --- Windows --------------------------------------------------------------------------------------


class WindowsScheduler:
    name = "task-scheduler"

    def __init__(self, run: Run = run_tool, user: str | None = None) -> None:
        self._run = run
        domain = os.environ.get("USERDOMAIN", "")
        self.user = user or "\\".join(p for p in (domain, getpass.getuser()) if p)

    def task_xml(self, campaign: Campaign, command: Sequence[str]) -> str:
        delay = f"PT{int(RANDOM_DELAY.total_seconds() // 60)}M"
        start = max(campaign.starts_on, date.today().isoformat())  # noqa: DTZ011 - local day
        triggers = "".join(
            "<CalendarTrigger>"
            f"<StartBoundary>{start}T{at}:00</StartBoundary>"
            "<Enabled>true</Enabled>"
            f"<RandomDelay>{delay}</RandomDelay>"
            "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>"
            "</CalendarTrigger>"
            for at in campaign.times
        )
        arguments = subprocess.list2cmdline(list(command[1:]))
        return (
            '<?xml version="1.0" encoding="UTF-16"?>'
            '<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
            "<RegistrationInfo><Author>ISP Bench</Author>"
            f"<Description>{escape(' '.join(campaign.title.split()))}</Description>"
            "</RegistrationInfo>"
            f"<Triggers>{triggers}</Triggers>"
            '<Principals><Principal id="Author">'
            f"<UserId>{escape(self.user)}</UserId>"
            "<LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>"
            "</Principal></Principals>"
            "<Settings>"
            "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>"
            "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>"
            "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>"
            "<StartWhenAvailable>true</StartWhenAvailable>"
            f"<ExecutionTimeLimit>PT{LIMIT_HOURS}H</ExecutionTimeLimit>"
            "</Settings>"
            '<Actions Context="Author"><Exec>'
            f"<Command>{escape(command[0])}</Command><Arguments>{escape(arguments)}</Arguments>"
            "</Exec></Actions></Task>"
        )

    def install(self, campaign: Campaign, arguments: Sequence[str]) -> None:
        xml = self.task_xml(campaign, [*scheduled_command(), *arguments])
        with tempfile.TemporaryDirectory(prefix="ispbench-task-") as folder:
            path = Path(folder) / "task.xml"
            path.write_text(xml, encoding="utf-16")
            name = TASK_PREFIX + campaign.id
            checked(self._run, ["schtasks", "/Create", "/TN", name, "/XML", str(path), "/F"])

    def remove(self, campaign_id: str) -> None:
        if campaign_id in self.installed():
            name = TASK_PREFIX + campaign_id
            checked(self._run, ["schtasks", "/Delete", "/TN", name, "/F"])

    def installed(self) -> set[str]:
        listing = self._run(["schtasks", "/Query", "/FO", "CSV", "/NH"]).stdout
        names = {row[0].lstrip("\\") for row in csv.reader(io.StringIO(listing)) if row}
        return {n.removeprefix(TASK_PREFIX) for n in names if n.startswith(TASK_PREFIX)}


# --- nowhere: demonstrations and tests ------------------------------------------------------------


class MemoryScheduler:
    """Remembers what it was asked and never runs anything."""

    name = "memory"

    def __init__(self) -> None:
        self.tasks: dict[str, tuple[str, ...]] = {}

    def install(self, campaign: Campaign, arguments: Sequence[str]) -> None:
        self.tasks[campaign.id] = tuple(arguments)

    def remove(self, campaign_id: str) -> None:
        self.tasks.pop(campaign_id, None)

    def installed(self) -> set[str]:
        return set(self.tasks)


# --- this computer --------------------------------------------------------------------------------


def _systemd() -> Scheduler:
    if not shutil.which("systemctl"):
        raise SchedulerError(tr("este sistema não tem um agendador que o app saiba usar (systemd)"))
    if run_tool(["systemctl", "--user", "show-environment"]).returncode != 0:
        raise SchedulerError(
            tr(
                "o agendador do sistema (systemd do usuário) não respondeu; ele precisa de uma "
                "sessão de usuário normal"
            )
        )
    return SystemdScheduler()


def system_scheduler() -> Scheduler:
    """The scheduler of this system. Raises ``SchedulerError`` when there is none to use."""
    return WindowsScheduler() if os.name == "nt" else _systemd()
