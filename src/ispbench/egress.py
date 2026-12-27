"""Sending a whole run through one connection, with others plugged in at the same time.

A notebook on the cable and on the Wi-Fi uses only one of them, whichever the system prefers. To
measure both, each socket of the run is tied to a network card before it sends anything:

- **Linux:** ``SO_BINDTODEVICE``, which needs no privilege since the kernel 5.7. The route is then
  looked up among those of that card.
- **Windows:** ``IP_UNICAST_IF``, and the address of the card for the ping, which has no socket.

The connection travels in a context variable, so everything a run starts (tasks and threads made
with ``asyncio.to_thread``) follows it without being told. TCP and UDP sockets made by ``asyncio``,
by us or by a library, are tied by the event loop (``run``); the few others call ``tie``.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
import struct
import sys
from collections.abc import Coroutine, Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ispbench.domain import Medium

_IP_UNICAST_IF = 31
_IPV6_UNICAST_IF = 31
"""Not in Python's ``socket``; from ``ws2ipdef.h``."""


@dataclass(frozen=True, slots=True)
class Link:
    """A connection this computer could use now: a card with a way to the internet."""

    interface: str
    medium: Medium
    index: int = 0
    source_v4: str | None = None
    source_v6: str | None = None
    simulated: bool = False


_current: ContextVar[Link | None] = ContextVar("ispbench_link", default=None)


def current() -> Link | None:
    return _current.get()


@contextlib.contextmanager
def through(link: Link | None) -> Iterator[None]:
    """Everything sent inside goes by ``link``; with ``None``, by the one the system picks."""
    token = _current.set(link)
    try:
        yield
    finally:
        _current.reset(token)


class _Socket(Protocol):
    @property
    def family(self) -> int: ...
    def setsockopt(self, level: int, option: int, value: Any, /) -> None: ...
    def getsockopt(self, level: int, option: int, length: int, /) -> bytes: ...


def tie(sock: _Socket, destination: str | None = None) -> None:
    """Make ``sock`` leave by the current connection. What stays inside this computer is left
    alone."""
    link = _current.get()
    if link is None or link.simulated or sock.family not in (socket.AF_INET, socket.AF_INET6):
        return
    if destination is not None and _is_local(destination):
        return
    if sys.platform == "linux":
        # Only once: changing it afterwards is what needs a privilege.
        if not sock.getsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, 16).strip(b"\0"):
            name = link.interface.encode() + b"\0"
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, name)
    elif sys.platform == "win32":
        if sock.family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, _IPV6_UNICAST_IF, struct.pack("=I", link.index))
        else:  # this one, in network order
            sock.setsockopt(socket.IPPROTO_IP, _IP_UNICAST_IF, struct.pack("!I", link.index))


def _is_local(address: str) -> bool:
    try:
        return ipaddress.ip_address(address.partition("%")[0]).is_loopback
    except ValueError:
        return False


def can_choose(link: Link) -> bool:
    """Whether this system lets an ordinary program pick the card, and takes the answers."""
    if link.simulated:
        return True
    if sys.platform not in ("linux", "win32") or _drops_answers(link.interface):
        return False
    with through(link), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            tie(sock)
        except OSError:
            return False
    return True


def _drops_answers(interface: str) -> bool:
    """With the strict reverse path filter (RFC 3704), Linux throws away what arrives by a card
    that is not the preferred way back."""
    modes = []
    for name in ("all", interface):
        try:
            modes.append(int(Path(f"/proc/sys/net/ipv4/conf/{name}/rp_filter").read_text()))
        except OSError, ValueError:
            continue
    return bool(modes) and max(modes) == 1


class _Loop(asyncio.EventLoop):
    """The system's own event loop, tying each socket before it goes out."""

    async def sock_connect(self, sock: socket.socket, address: Any) -> None:
        tie(sock, str(address[0]) if isinstance(address, tuple) else None)
        await super().sock_connect(sock, address)

    async def create_datagram_endpoint(self, *args: Any, **kwargs: Any) -> Any:
        transport, protocol = await super().create_datagram_endpoint(*args, **kwargs)
        peer = kwargs.get("remote_addr")
        tie(transport.get_extra_info("socket"), str(peer[0]) if peer else None)
        return transport, protocol


def run[T](work: Coroutine[Any, Any, T]) -> T:
    """``asyncio.run`` for what may have to go by a chosen connection."""
    return asyncio.run(work, loop_factory=_Loop)


__all__ = ["Link", "can_choose", "current", "run", "through", "tie"]
