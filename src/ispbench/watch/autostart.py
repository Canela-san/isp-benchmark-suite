"""Keeping the outage watch running, by the system's own means and at the user's level
(docs/adr/0019).

- **Linux:** a service of the user's systemd, started with the session and restarted if it falls.
- **Windows:** a task that starts at sign-in.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol
from xml.sax.saxutils import escape

from ispbench import paths
from ispbench.campaigns.schedule import (
    Run,
    SystemdScheduler,
    WindowsScheduler,
    checked,
    one_line,
    system_scheduler,
    systemd_quote,
)
from ispbench.launch import background_command

UNIT = "ispbench-watch.service"
TASK = "ISPBench-watch"
EXIT_REPLACED = 75
"""The app was updated: systemd starts the new one."""


class Autostart(Protocol):
    def install(self, arguments: Sequence[str] = ()) -> None:
        """Start it now and at every sign-in. ``arguments`` go after ``ispbench watch``."""
        ...

    def remove(self) -> None:
        """Stop it and forget it; not an error when there was none."""
        ...

    def installed(self) -> bool: ...

    def start(self) -> None:
        """Start it again if it is not running."""
        ...


def run_arguments(db_path: Path | None = None) -> list[str]:
    """What goes after ``ispbench watch``. The database only when it is not the usual."""
    if db_path is None or Path(db_path).resolve() == paths.database_path().resolve():
        return ["run"]
    return ["run", "--db", str(Path(db_path).resolve())]


class SystemdWatch:
    def __init__(self, scheduler: SystemdScheduler | None = None) -> None:
        found = scheduler or SystemdScheduler()
        self.folder, self._run = found.folder, found._run
        self.path = self.folder / UNIT

    def unit(self, command: Sequence[str]) -> str:
        data_dir = os.environ.get("ISPBENCH_DATA_DIR", "").strip()
        environment = (
            [f"Environment={systemd_quote(f'ISPBENCH_DATA_DIR={data_dir}')}"] if data_dir else []
        )
        return "\n".join(
            [
                "# Written by ISP Bench; it is replaced and removed by the app.",
                "[Unit]",
                "Description=ISP Bench: vigia de quedas",
                f"ConditionFileIsExecutable={one_line(command[0])}",
                "",
                "[Service]",
                *environment,
                "ExecStart=" + " ".join(systemd_quote(part) for part in command),
                "Restart=on-failure",
                "RestartSec=20",
                "Nice=5",
                "",
                "[Install]",
                "WantedBy=default.target",
                "",
            ]
        )

    def install(self, arguments: Sequence[str] = ()) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        command = [*background_command("watch"), *arguments]
        self.path.write_text(self.unit(command), encoding="utf-8")
        try:
            checked(self._run, ["systemctl", "--user", "daemon-reload"])
            checked(self._run, ["systemctl", "--user", "enable", UNIT])
            checked(self._run, ["systemctl", "--user", "restart", UNIT])
        except Exception:
            self.remove()
            raise

    def remove(self) -> None:
        if not self.path.exists():
            return
        self._run(["systemctl", "--user", "disable", "--now", UNIT])
        self.path.unlink(missing_ok=True)
        self._run(["systemctl", "--user", "daemon-reload"])

    def installed(self) -> bool:
        return self.path.exists()

    def start(self) -> None:
        self._run(["systemctl", "--user", "start", UNIT])


class WindowsWatch:
    def __init__(self, scheduler: WindowsScheduler | None = None) -> None:
        found = scheduler or WindowsScheduler()
        self.user, self._run = found.user, found._run

    def task_xml(self, command: Sequence[str]) -> str:
        user = escape(self.user)
        arguments = escape(subprocess.list2cmdline(list(command[1:])))
        return (
            '<?xml version="1.0" encoding="UTF-16"?>'
            '<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
            "<RegistrationInfo><Author>ISP Bench</Author>"
            "<Description>Vigia de quedas</Description></RegistrationInfo>"
            f"<Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId>"
            "</LogonTrigger></Triggers>"
            f'<Principals><Principal id="Author"><UserId>{user}</UserId>'
            "<LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>"
            "</Principal></Principals>"
            "<Settings>"
            "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>"
            "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>"
            "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>"
            "<StartWhenAvailable>true</StartWhenAvailable>"
            # Without this Windows ends any task after three days.
            "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>"
            "<Priority>7</Priority>"
            "<RestartOnFailure><Interval>PT1M</Interval><Count>10</Count></RestartOnFailure>"
            "</Settings>"
            '<Actions Context="Author"><Exec>'
            f"<Command>{escape(command[0])}</Command><Arguments>{arguments}</Arguments>"
            "</Exec></Actions></Task>"
        )

    def install(self, arguments: Sequence[str] = ()) -> None:
        xml = self.task_xml([*background_command("watch"), *arguments])
        with tempfile.TemporaryDirectory(prefix="ispbench-task-") as folder:
            path = Path(folder) / "task.xml"
            path.write_text(xml, encoding="utf-16")
            checked(self._run, ["schtasks", "/Create", "/TN", TASK, "/XML", str(path), "/F"])
        checked(self._run, ["schtasks", "/Run", "/TN", TASK])

    def remove(self) -> None:
        if self.installed():
            self._run(["schtasks", "/End", "/TN", TASK])
            checked(self._run, ["schtasks", "/Delete", "/TN", TASK, "/F"])

    def installed(self) -> bool:
        return self._run(["schtasks", "/Query", "/TN", TASK]).returncode == 0

    def start(self) -> None:
        self._run(["schtasks", "/Run", "/TN", TASK])


class MemoryAutostart:
    """Demonstrations and tests: it remembers what it was asked and starts nothing."""

    def __init__(self) -> None:
        self.arguments: tuple[str, ...] | None = None
        self.since: datetime | None = None

    def install(self, arguments: Sequence[str] = ()) -> None:
        self.arguments, self.since = tuple(arguments), datetime.now().astimezone()

    def remove(self) -> None:
        self.arguments = self.since = None

    def installed(self) -> bool:
        return self.arguments is not None

    def start(self) -> None:
        return None


def system_autostart() -> Autostart:
    """Raises ``SchedulerError`` when this system has nothing to start it with."""
    scheduler = system_scheduler()
    if isinstance(scheduler, WindowsScheduler):
        return WindowsWatch(scheduler)
    assert isinstance(scheduler, SystemdScheduler)  # noqa: S101 - there are only the two
    return SystemdWatch(scheduler)


__all__ = ["Autostart", "MemoryAutostart", "Run", "system_autostart"]
