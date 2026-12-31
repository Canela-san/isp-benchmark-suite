"""How to start ISP Bench again from the outside: the window starting a measurement, the system's
scheduler starting a campaign."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def cli_command() -> list[str]:
    """How to call the command line from here: the sibling executable in the installed app, or
    this Python with ``-m ispbench`` when running from the source tree."""
    if getattr(sys, "frozen", False):
        name = "ispbench.exe" if sys.platform == "win32" else "ispbench"
        return [str(Path(sys.executable).with_name(name))]
    return [sys.executable, "-m", "ispbench"]


def app_command() -> list[str]:
    """The window itself, once more."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "ispbench.gui.app"]


def scheduled_command() -> list[str]:
    """What a timer of the system runs."""
    return background_command("run")


def background_command(command: str) -> list[str]:
    """How the system runs ``ispbench command`` by itself. The path must survive updates, and on
    Windows the program must not open a console window in front of whatever the person is doing:
    the windowed one takes ``--command`` instead."""
    from ispbench.doctor import install_kind

    kind = install_kind()
    if kind == "deb":
        return ["/usr/bin/ispbench", command]
    if kind == "msix":
        # The package's own folder changes with every version; its alias does not.
        alias = Path(os.environ["LOCALAPPDATA"], "Microsoft", "WindowsApps", "ispbench-gui.exe")
        return [str(alias), f"--{command}"]
    if os.name != "nt":
        return [*cli_command(), command]
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).with_name("ispbench-gui.exe")), f"--{command}"]
    windowed = Path(sys.executable).with_name("pythonw.exe")
    return [str(windowed if windowed.exists() else sys.executable), "-m", "ispbench", command]
