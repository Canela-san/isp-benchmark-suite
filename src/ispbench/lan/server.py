"""The partner on the cable: ``ispbench serve``.

It only listens while the person keeps it on, answers one client computer at a time, and gives up
after a few wrong codes, so a stranger on the same network cannot use it nor guess its code.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import os
import platform
import secrets
import socket
import time
from collections.abc import Callable
from typing import Any

from ispbench.i18n import tr
from ispbench.lan import protocol
from ispbench.lan.protocol import LanError

BLOCK = 256 * 1024
MAX_WRONG_CODES = 5
MAX_TASK_S = 120.0
IDLE_S = 30 * 60.0
"""Forgotten on, it turns itself off."""
REPORT_S = 0.02
"""How often an upload says how much arrived: many times within a 250 ms sample."""

Sink = Callable[[dict[str, Any]], None]


def is_local(address: str) -> bool:
    """Only the person's own network: never the internet."""
    ip = ipaddress.ip_address(address.split("%")[0])
    mapped = getattr(ip, "ipv4_mapped", None)
    ip = mapped or ip
    return ip.is_private or ip.is_loopback or ip.is_link_local


class _Discovery(asyncio.DatagramProtocol):
    def __init__(self, answer: bytes) -> None:
        self.answer = answer
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        assert isinstance(transport, asyncio.DatagramTransport)  # noqa: S101 - asyncio's contract
        self.transport = transport

    def datagram_received(self, data: bytes, addr: tuple[str | Any, int]) -> None:
        if data == protocol.DISCOVERY and self.transport and is_local(str(addr[0])):
            self.transport.sendto(self.answer, addr)


class LanServer:
    def __init__(
        self,
        *,
        code: str | None = None,
        port: int = protocol.PORT,
        host: str = "0.0.0.0",  # noqa: S104 - the point is to be reached from the network
        medium: str | None = None,
        sink: Sink | None = None,
        idle_s: float = IDLE_S,
        discovery_port: int = protocol.PORT,
    ) -> None:
        self.discovery_port = discovery_port
        self.code = code or protocol.new_code()
        self.host = host
        self.port = port
        self.medium = medium
        self.name = platform.node().split(".")[0] or "computador"
        self.sink = sink or (lambda _: None)
        self.idle_s = idle_s
        self.wrong_codes = 0
        self.stopped = asyncio.Event()
        self._client: str | None = None
        self._tasks = 0
        self._last = time.monotonic()
        self._server: asyncio.Server | None = None
        self._discovery: asyncio.BaseTransport | None = None

    def _emit(self, event: str, **fields: Any) -> None:
        self.sink({"event": event, **fields})

    async def start(self) -> None:
        try:
            self._server = await asyncio.start_server(self._accept, self.host, self.port)
        except OSError as exc:
            raise LanError(
                tr(
                    "não deu para abrir a porta {port}: {reason}. Já há outro servidor ligado "
                    "neste computador?"
                ).format(port=self.port, reason=exc.strerror or exc)
            ) from exc
        self.port = self._server.sockets[0].getsockname()[1]
        answer = json.dumps(
            {
                "app": "ispbench",
                "protocol": protocol.VERSION,
                "port": self.port,
                "name": self.name,
                "medium": self.medium,
            }
        ).encode()
        loop = asyncio.get_running_loop()
        # Without the search the address can still be typed: not a reason to give up.
        with contextlib.suppress(OSError):
            self._discovery, _ = await loop.create_datagram_endpoint(
                lambda: _Discovery(answer), local_addr=(self.host, self.discovery_port)
            )
        self._emit("serving", code=self.code, port=self.port, name=self.name)

    async def run(self) -> None:
        """Serve until stopped, forgotten or attacked."""
        await self.start()
        try:
            while not self.stopped.is_set():
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(1.0):
                        await self.stopped.wait()
                if self._tasks == 0 and time.monotonic() - self._last > self.idle_s:
                    self._emit("stopped", reason="idle")
                    return
        finally:
            await self.close()

    async def close(self) -> None:
        self.stopped.set()
        if self._discovery is not None:
            self._discovery.close()
        if self._server is not None:
            self._server.close()
            self._server.close_clients()
            await self._server.wait_closed()

    # --- one connection -------------------------------------------------------------------------

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = str(writer.get_extra_info("peername")[0])
        entered = False
        try:
            if not is_local(peer) or self.stopped.is_set():
                return
            operation = await self._handshake(reader, writer, peer)
            if operation is None:
                return
            entered = True
            self._tasks += 1
            if self._client is None:
                self._emit("client", address=peer)
            self._client = peer
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(MAX_TASK_S):
                    await getattr(self, f"_{operation}")(reader, writer)
        except OSError, LanError, TimeoutError, asyncio.IncompleteReadError, ValueError:
            pass  # the other side left, or was never one of ours
        finally:
            if entered:
                self._tasks -= 1
                self._last = time.monotonic()
                if self._tasks == 0:
                    self._client = None
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def _handshake(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, peer: str
    ) -> str | None:
        ours = secrets.token_hex(16)
        greeting = {"app": "ispbench", "protocol": protocol.VERSION, "nonce": ours}
        await protocol.send(writer, greeting | {"name": self.name, "medium": self.medium})
        asked = await protocol.receive(reader)
        theirs = str(asked.get("nonce", ""))
        if not protocol.same(asked.get("proof"), protocol.proof(self.code, "client", ours, theirs)):
            self.wrong_codes += 1
            self._emit("wrong_code", address=peer, count=self.wrong_codes)
            await protocol.send(writer, {"error": "code"})
            if self.wrong_codes >= MAX_WRONG_CODES:
                self._emit("stopped", reason="wrong_codes")
                self.stopped.set()
            return None
        if self._client not in (None, peer):
            await protocol.send(writer, {"error": "busy"})
            return None
        operation = asked.get("operation")
        if operation not in protocol.OPERATIONS:
            await protocol.send(writer, {"error": "operation"})
            return None
        await protocol.send(
            writer, {"ok": True, "proof": protocol.proof(self.code, "server", theirs, ours)}
        )
        return str(operation)

    async def _echo(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        sock: socket.socket | None = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        while data := await reader.read(64):
            writer.write(data)
            await writer.drain()

    async def _download(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        del reader
        block = os.urandom(BLOCK)
        writer.transport.set_write_buffer_limits(high=4 * BLOCK)
        while not self.stopped.is_set():
            writer.write(block)
            await writer.drain()

    async def _upload(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        total, told = 0, time.monotonic()
        while data := await reader.read(BLOCK):
            total += len(data)
            now = time.monotonic()
            if now - told >= REPORT_S:
                told = now
                writer.write(total.to_bytes(8, "big"))
                await writer.drain()
