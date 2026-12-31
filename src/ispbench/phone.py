"""Notices on the phone, through a server of ntfy (https://ntfy.sh). Off until the person asks.

Whoever knows the name of a topic reads what goes to it, so the app draws one that nobody guesses.
The server keeps a notice for some hours, and that is wanted here: when the internet of the home is
down, so is the phone on its Wi-Fi.
"""

from __future__ import annotations

import ipaddress
import re
import secrets
import time
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

from ispbench.config import NTFY, Config

LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"
"""Without the ones that look like another on a small screen: i, l, o, 0 and 1."""
TOPIC = re.compile(r"[-_A-Za-z0-9]{1,64}")
WAIT_S = 10.0
TRIES = 3
AGAIN_S = 5.0
MOST_BYTES = 3000
"""Of the text. Above 4,096 the server would send it as a file."""


def new_topic() -> str:
    """Twelve letters drawn: about 10^18 names, and still possible to type on a phone."""
    drawn = ["".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(3)]
    return "-".join(("ispbench", *drawn))


def server_problem(address: str) -> bool:
    """Whether notices must not go there. Without encryption, only inside the home."""
    parts = urlsplit(address)
    if not parts.hostname or parts.username or parts.query or parts.fragment:
        return True
    if parts.scheme == "https":
        return False
    if parts.scheme != "http":
        return True
    try:
        return not ipaddress.ip_address(parts.hostname).is_private
    except ValueError:
        return not parts.hostname.endswith((".local", ".lan", ".home.arpa"))


def is_on(config: Config) -> bool:
    return config.phone and bool(TOPIC.fullmatch(config.phone_topic))


def _cut(text: str) -> str:
    raw = text.encode()
    return text if len(raw) <= MOST_BYTES else raw[:MOST_BYTES].decode(errors="ignore") + "…"


def send(config: Config, title: str, text: str, *, tries: int = TRIES,
         sleep: Callable[[float], object] = time.sleep,
         transport: httpx.BaseTransport | None = None) -> bool:  # fmt: skip
    """Whether the server took it. Right after an outage the first try may still fail."""
    server = config.phone_server or NTFY
    if not is_on(config) or server_problem(server):
        return False
    notice = {"topic": config.phone_topic, "title": title, "message": _cut(text)}
    for turn in range(tries):
        if turn:
            sleep(AGAIN_S)
        try:
            with httpx.Client(timeout=WAIT_S, transport=transport) as client:
                answer = client.post(server.rstrip("/") + "/", json=notice,
                                     headers={"User-Agent": "ispbench"})  # fmt: skip
        except httpx.HTTPError:
            continue
        if answer.is_success:
            return True
        if answer.status_code < 500:
            return False  # it understood, and does not want it: asking again is a nuisance
    return False


__all__ = ["is_on", "new_topic", "send", "server_problem"]
