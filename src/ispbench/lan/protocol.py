"""What the two computers say to each other (docs/adr/0015-modo-parceiro.md).

One TCP connection per task. The server greets with a random number; the client answers with its
own and a proof that it knows the pairing code (HMAC-SHA256), and the server proves it back. The
code itself never travels. After that:

- ``echo``: every byte is sent back at once (latency);
- ``download``: the server sends random data until the client closes;
- ``upload``: the client sends, and the server says how much arrived (8 bytes, big-endian).

It is a test between two computers of the same person, not a secure channel: nothing but random
data goes through it.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from typing import Any

from ispbench.i18n import tr

VERSION = 1
PORT = 47815
"""TCP for the tests, UDP for finding each other."""
DISCOVERY = b"ispbench?" + str(VERSION).encode()
CODE_DIGITS = 6
MAX_LINE = 4096
HANDSHAKE_S = 5.0
OPERATIONS = ("echo", "download", "upload")


class LanError(RuntimeError):
    """The partner is not there, refused, or stopped. The message is for the person."""


class WrongCodeError(LanError):
    pass


def new_code() -> str:
    return f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"


def clean_code(text: str) -> str:
    """``482 913`` and ``482-913`` as people type them."""
    return "".join(c for c in text if c.isdigit())


def proof(code: str, who: str, first: str, second: str) -> str:
    message = f"{who}|{first}|{second}".encode()
    return hmac.new(code.encode(), message, hashlib.sha256).hexdigest()


def same(a: object, b: str) -> bool:
    return isinstance(a, str) and hmac.compare_digest(a.encode(), b.encode())


async def send(writer: asyncio.StreamWriter, message: dict[str, Any]) -> None:
    writer.write(json.dumps(message).encode() + b"\n")
    await writer.drain()


async def receive(reader: asyncio.StreamReader) -> dict[str, Any]:
    async with asyncio.timeout(HANDSHAKE_S):
        line = await reader.readline()
    if not line.endswith(b"\n") or len(line) > MAX_LINE:
        raise LanError(tr("o outro computador não respondeu como o ISP Bench"))
    try:
        data = json.loads(line)
    except ValueError as exc:
        raise LanError(tr("o outro computador não respondeu como o ISP Bench")) from exc
    if not isinstance(data, dict):
        raise LanError(tr("o outro computador não respondeu como o ISP Bench"))
    return data
