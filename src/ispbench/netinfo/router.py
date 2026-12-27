"""Which router this is: most of them answer that by UPNP, the way they do to a video game.

One question goes to the local network (it never leaves it), and only the router's own answer is
read: its maker and its model. The answer also has a serial number, which is not looked at.
"""

from __future__ import annotations

import contextlib
import html
import http.client
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from ispbench.egress import tie
from ispbench.netinfo.hardware import joined, short_maker

PORT = 1900
GROUP = ("239.255.255.250", PORT)
SEARCH = (
    b"M-SEARCH * HTTP/1.1\r\n"
    b"HOST: 239.255.255.250:1900\r\n"
    b'MAN: "ssdp:discover"\r\n'
    b"MX: 1\r\n"
    b"ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n"
)
MAX_ANSWER = 64 * 1024
MAX_NAME = 60


@dataclass(frozen=True, slots=True)
class Router:
    maker: str | None = None
    model: str | None = None

    @property
    def name(self) -> str | None:
        return joined(self.maker, self.model)


def find_router(gateway: str, *, timeout: float = 2.0) -> Router | None:
    """Ask the router at ``gateway`` what it is. ``None`` when it does not say."""
    location = _location(gateway, timeout)
    if location is None:
        return None
    text = _description(gateway, location, timeout)
    return None if text is None else parse_description(text)


def _location(gateway: str, timeout: float) -> str | None:
    """Where the router keeps its description."""
    end = time.monotonic() + timeout
    with (
        contextlib.suppress(OSError),
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as handle,
    ):
        tie(handle, gateway)
        handle.connect((gateway, PORT))
        own = handle.getsockname()[0]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as search:
            # By the card that leads to the router, even with a VPN or a second network.
            search.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(own))
            search.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            tie(search, gateway)
            search.bind((own, 0))
            for destination in (GROUP, (gateway, PORT)):
                with contextlib.suppress(OSError):
                    search.sendto(SEARCH, destination)
            while (left := end - time.monotonic()) > 0:
                search.settimeout(left)
                try:
                    data, (address, _) = search.recvfrom(4096)
                except ConnectionResetError:
                    continue  # Windows: the router refused the direct question
                if address != gateway:
                    continue
                found = re.search(rb"^location:\s*(\S+)", data, re.IGNORECASE | re.MULTILINE)
                if found:
                    return found[1].decode("ascii", "replace")
    return None


def _description(gateway: str, location: str, timeout: float) -> str | None:
    """The description, read from the router itself and from nowhere else it may point to."""
    try:
        parts = urlsplit(location)
        host, port = parts.hostname, parts.port or 80
    except ValueError:
        return None
    if parts.scheme != "http" or host != gateway:
        return None
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    connection = http.client.HTTPConnection(gateway, port, timeout=timeout)
    try:
        connection.sock = _connected(gateway, port, timeout)
        connection.request("GET", path)
        answer = connection.getresponse()
        if answer.status != 200:
            return None
        return answer.read(MAX_ANSWER).decode("utf-8", "replace")
    except OSError, http.client.HTTPException, ValueError:
        return None
    finally:
        connection.close()


def _connected(gateway: str, port: int, timeout: float) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        tie(sock, gateway)
        sock.connect((gateway, port))
    except OSError:
        sock.close()
        raise
    return sock


def parse_description(text: str) -> Router | None:
    """The first maker and model of the document are the device's own."""

    def first(tag: str) -> str | None:
        match = re.search(rf"<{tag}>\s*([^<]*?)\s*</{tag}>", text)
        if match is None:
            return None
        clean = "".join(c for c in html.unescape(match[1]) if c.isprintable())
        return " ".join(clean.split())[:MAX_NAME] or None

    router = Router(short_maker(first("manufacturer")), first("modelName"))
    return router if router.name else None
