"""Whether there is a newer version, and how to get it.

Who installed by apt has the answer in the computer: the system asks the repository every day, and
here it is only read. GitHub is asked once a day, only for who said yes. The Microsoft Store looks
after its own."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from ispbench import __version__
from ispbench.config import Config
from ispbench.domain.clock import format_utc, parse_utc

if TYPE_CHECKING:
    import httpx

LATEST = "https://api.github.com/repos/Canela-san/isp-benchmark-suite/releases/latest"
PAGE = "https://github.com/Canela-san/isp-benchmark-suite/releases/latest"
NOTES = "https://github.com/Canela-san/isp-benchmark-suite/releases/tag/v{version}"
APT = "sudo apt update && sudo apt install ispbench"
EVERY = timedelta(days=1)
BY_THE_SYSTEM = ("msix",)


def number(version: str) -> tuple[int, ...]:
    """``v0.9.0`` to ``(0, 9, 0)``; nothing for what is not a version."""
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(int(x) for x in match.groups()) if match else ()


def kind() -> str:
    from ispbench.doctor import install_kind

    return install_kind()


def brought_by_the_system() -> bool:
    return kind() in BY_THE_SYSTEM


def is_due(config: Config, now: datetime) -> bool:
    if config.updates != "yes" or brought_by_the_system():
        return False
    try:
        return now - parse_utc(config.updates_at) >= EVERY
    except ValueError:
        return True


def ask_github(transport: httpx.BaseTransport | None = None) -> str:
    """The version of its last release, or nothing when it does not say."""
    import httpx  # a tenth of a second, that opening the app does not need to pay

    try:
        with httpx.Client(timeout=10, transport=transport) as client:
            answer = client.get(LATEST, headers={"User-Agent": "ispbench"})
            tag = answer.json().get("tag_name") if answer.is_success else None
    except httpx.HTTPError, ValueError, AttributeError:
        tag = None
    return tag.removeprefix("v") if isinstance(tag, str) and number(tag) else ""


def look(config: Config, now: datetime, transport: httpx.BaseTransport | None = None) -> Config:
    """The choices with what was found in them. Without an answer, it asks again tomorrow."""
    found = ask_github(transport) or config.updates_found
    return config.with_(updates_at=format_utc(now), updates_found=found)


def from_apt() -> str:
    """The version the package system would install now. Nobody is asked: it is what the computer
    already knows."""
    program = shutil.which("apt-cache")
    if program is None or kind() != "deb":
        return ""
    try:
        done = subprocess.run(  # noqa: S603 - a fixed program and a fixed name
            [program, "policy", "ispbench"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
            check=False, env={**os.environ, "LC_ALL": "C"},
        )  # fmt: skip
    except OSError, subprocess.TimeoutExpired:
        return ""
    found = re.search(r"^\s*Candidate:\s*(\d+\.\d+\.\d+)\b", done.stdout, re.MULTILINE)
    return found[1] if found else ""


def look_around(config: Config, now: datetime) -> Config:
    """The choices with the newest version that the computer or GitHub knows of."""
    if config.updates == "no":
        return config
    if is_due(config, now):
        config = look(config, now)
    here = from_apt()
    if number(here) > number(config.updates_found):
        config = config.with_(updates_found=here)
    return config


def _mark() -> tuple[int, int, int] | None:
    if not getattr(sys, "frozen", False):
        return None
    try:
        now = Path(sys.executable).stat()
    except OSError:
        return None
    return now.st_ino, now.st_mtime_ns, now.st_size


_OPENED_WITH = _mark()


def replaced() -> bool:
    """The app was updated while it is open: what is running is the old one, and a part of it that
    was not read yet is no longer there."""
    now = _mark()
    return _OPENED_WITH is not None and now is not None and now != _OPENED_WITH


def newer(config: Config) -> str:
    """The version there is and this is not, or nothing."""
    if config.updates == "no" or config.updates_found == config.updates_off:
        return ""
    return config.updates_found if number(config.updates_found) > number(__version__) else ""


__all__ = [
    "APT", "NOTES", "PAGE", "ask_github", "brought_by_the_system", "from_apt", "is_due", "kind",
    "look", "look_around", "newer", "number", "replaced",
]  # fmt: skip
