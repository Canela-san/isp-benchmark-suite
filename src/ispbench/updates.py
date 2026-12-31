"""Whether there is a newer version. Only for who said yes, once a day, and only where nobody else
brings it: apt and the Microsoft Store look after theirs."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from ispbench import __version__
from ispbench.config import Config
from ispbench.domain.clock import format_utc, parse_utc

if TYPE_CHECKING:
    import httpx

LATEST = "https://api.github.com/repos/Canela-san/isp-benchmark-suite/releases/latest"
PAGE = "https://github.com/Canela-san/isp-benchmark-suite/releases/latest"
EVERY = timedelta(days=1)
BY_THE_SYSTEM = ("deb", "msix")


def number(version: str) -> tuple[int, ...]:
    """``v0.9.0`` to ``(0, 9, 0)``; nothing for what is not a version."""
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(int(x) for x in match.groups()) if match else ()


def brought_by_the_system() -> bool:
    from ispbench.doctor import install_kind

    return install_kind() in BY_THE_SYSTEM


def is_due(config: Config, now: datetime) -> bool:
    if config.updates != "yes" or brought_by_the_system():
        return False
    try:
        return now - parse_utc(config.updates_at) >= EVERY
    except ValueError:
        return True


def look(config: Config, now: datetime, transport: httpx.BaseTransport | None = None) -> Config:
    """The choices with what was found in them. Without an answer, it asks again tomorrow."""
    import httpx  # a tenth of a second, that opening the app does not need to pay

    found = config.updates_found
    try:
        with httpx.Client(timeout=10, transport=transport) as client:
            answer = client.get(LATEST, headers={"User-Agent": "ispbench"})
            tag = answer.json().get("tag_name") if answer.is_success else None
    except httpx.HTTPError, ValueError, AttributeError:
        tag = None
    if isinstance(tag, str) and number(tag):
        found = tag.removeprefix("v")
    return config.with_(updates_at=format_utc(now), updates_found=found)


def newer(config: Config) -> str:
    """The version there is and this is not, or nothing."""
    if config.updates != "yes" or config.updates_found == config.updates_off:
        return ""
    return config.updates_found if number(config.updates_found) > number(__version__) else ""


__all__ = ["PAGE", "brought_by_the_system", "is_due", "look", "newer", "number"]
