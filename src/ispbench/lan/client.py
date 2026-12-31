"""Finding the partner and measuring against it."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import socket
import time
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import psutil

from ispbench.domain import Direction, ThroughputKind
from ispbench.i18n import N_, tr
from ispbench.lan import protocol
from ispbench.lan.protocol import LanError, WrongCodeError
from ispbench.lan.server import BLOCK, is_local
from ispbench.probes.base import TIMED_OUT, ProbeResult, ReplyKind
from ispbench.throughput import ByteCounter, ProviderUnavailableError, ServerInfo

ERRORS = {
    "code": N_("o código não confere. Veja o código na tela do outro computador"),
    "busy": N_("o outro computador está atendendo outro teste; espere ele terminar"),
    "operation": N_("o outro computador tem outra versão do ISP Bench; atualize os dois"),
}


@dataclass(frozen=True, slots=True)
class Partner:
    address: str
    port: int = protocol.PORT
    name: str = ""
    medium: str | None = None


# --- finding it -----------------------------------------------------------------------------------


def broadcast_addresses() -> list[str]:
    """Where to ask: the broadcast address of each network this computer is on."""
    found = ["255.255.255.255"]
    for addresses in psutil.net_if_addrs().values():
        for entry in addresses:
            if entry.family == socket.AF_INET and entry.broadcast:
                found.append(entry.broadcast)
    return list(dict.fromkeys(found))


class _Search(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.partners: dict[str, Partner] = {}

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        try:
            answer = json.loads(data)
            if answer["app"] != "ispbench" or answer["protocol"] != protocol.VERSION:
                return
            port, name = int(answer["port"]), str(answer["name"])[:60]
        except ValueError, KeyError, TypeError:
            return
        medium = answer.get("medium")
        self.partners[addr[0]] = Partner(addr[0], port, name, medium if medium else None)

    def error_received(self, exc: Exception) -> None:
        pass  # a network that does not take broadcasts: the others may


async def discover(
    wait_s: float = 1.5, addresses: Iterable[str] | None = None, port: int = protocol.PORT
) -> list[Partner]:
    """Servers on the networks of this computer, asked twice (a datagram may get lost)."""
    loop = asyncio.get_running_loop()
    transport, search = await loop.create_datagram_endpoint(
        _Search,
        local_addr=("0.0.0.0", 0),  # noqa: S104 - to ask, not to serve
        allow_broadcast=True,
    )
    try:
        for _ in range(2):
            for address in addresses or broadcast_addresses():
                with contextlib.suppress(OSError):
                    transport.sendto(protocol.DISCOVERY, (address, port))
            await asyncio.sleep(wait_s / 2)
    finally:
        transport.close()
    return sorted(search.partners.values(), key=lambda p: (p.name, p.address))


# --- talking to it --------------------------------------------------------------------------------


@asynccontextmanager
async def connect(
    partner: Partner, code: str, operation: str
) -> AsyncIterator[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
    """An open connection, both sides sure of the other, ready for ``operation``."""
    if not is_local(partner.address):
        raise LanError(tr("o servidor precisa estar na sua rede, não na internet"))
    try:
        async with asyncio.timeout(protocol.HANDSHAKE_S):
            reader, writer = await asyncio.open_connection(
                partner.address, partner.port, limit=4 * BLOCK
            )
    except (OSError, TimeoutError) as exc:
        raise LanError(
            tr(
                "não consegui falar com {address}. O servidor está ligado e os dois estão na "
                "mesma rede? Redes de convidados costumam isolar os aparelhos"
            ).format(address=partner.address)
        ) from exc
    try:
        try:
            greeting = await protocol.receive(reader)
            if greeting.get("app") != "ispbench" or greeting.get("protocol") != protocol.VERSION:
                raise LanError(tr(ERRORS["operation"]))
            theirs, ours = str(greeting.get("nonce", "")), secrets.token_hex(16)
            await protocol.send(
                writer,
                {
                    "nonce": ours,
                    "proof": protocol.proof(code, "client", theirs, ours),
                    "operation": operation,
                },
            )
            answer = await protocol.receive(reader)
        except (OSError, TimeoutError) as exc:
            raise LanError(tr("o outro computador parou de responder")) from exc
        if "error" in answer:
            message = tr(
                ERRORS.get(str(answer["error"])) or N_("o outro computador recusou o teste")
            )
            raise WrongCodeError(message) if answer["error"] == "code" else LanError(message)
        if not protocol.same(answer.get("proof"), protocol.proof(code, "server", ours, theirs)):
            raise WrongCodeError(tr("o outro computador não provou que conhece o código"))
        yield reader, writer
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


class PartnerEcho:
    """Latency to the partner over one connection kept open: one byte there and back."""

    def __init__(self, partner: Partner, code: str) -> None:
        self.partner = partner
        self.code = code
        self._stack = contextlib.AsyncExitStack()
        self._pipe: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None
        self._waiting: dict[int, asyncio.Future[int]] = {}
        self._next = 0
        self._reader: asyncio.Task[None] | None = None

    async def open(self) -> None:
        self._pipe = await self._stack.enter_async_context(connect(self.partner, self.code, "echo"))
        sock: socket.socket | None = self._pipe[1].get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._reader = asyncio.create_task(self._listen(self._pipe[0]))

    async def close(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
        await self._stack.aclose()

    async def _listen(self, reader: asyncio.StreamReader) -> None:
        with contextlib.suppress(OSError):
            while data := await reader.read(64):
                now = time.perf_counter_ns()
                for number in data:
                    waiting = self._waiting.pop(number, None)
                    if waiting is not None and not waiting.done():
                        waiting.set_result(now)

    async def echo(self, timeout: float) -> ProbeResult:
        gone = self._reader is None or self._reader.done()
        if self._pipe is None or gone or self._pipe[1].is_closing():
            return TIMED_OUT  # the partner left: silence, like any computer that is turned off
        number = self._next = (self._next + 1) % 256
        waiting: asyncio.Future[int] = asyncio.get_running_loop().create_future()
        self._waiting[number] = waiting
        start = time.perf_counter_ns()
        try:
            self._pipe[1].write(bytes([number]))
            async with asyncio.timeout(timeout):
                end = await waiting
        except TimeoutError, OSError:
            self._waiting.pop(number, None)
            return TIMED_OUT
        return ProbeResult(ReplyKind.REPLY, (end - start) // 1000, responder=self.partner.address)


class LanSpeed:
    """The speed test between the two computers, behind the same interface as the internet ones:
    timing, warm-up and summary are the same (``ispbench.throughput``)."""

    name = "lan"
    kind = ThroughputKind.LAN
    max_streams: int | None = 4
    prepared_for_s: float | None = None

    def __init__(self, partner: Partner, code: str) -> None:
        self.partner = partner
        self.code = code

    async def prepare(self) -> ServerInfo:
        try:
            async with connect(self.partner, self.code, "echo"):
                pass
        except LanError as exc:
            raise ProviderUnavailableError(str(exc)) from exc
        medium = self.partner.medium
        # Neither the name nor the address of the other computer is stored: they identify the home.
        return ServerInfo(
            server_name="Computador parceiro", raw={"medium": medium} if medium else {}
        )

    async def transfer(
        self, direction: Direction, counter: ByteCounter, stop: asyncio.Event, streams: int
    ) -> None:
        worker = self._download if direction is Direction.DOWNLOAD else self._upload
        async with asyncio.TaskGroup() as group:
            for _ in range(streams):
                group.create_task(worker(counter, stop))

    async def _download(self, counter: ByteCounter, stop: asyncio.Event) -> None:
        async with connect(self.partner, self.code, "download") as (reader, _):
            while not stop.is_set():
                data = await reader.read(BLOCK)
                if not data:
                    return
                counter.add(len(data))

    async def _upload(self, counter: ByteCounter, stop: asyncio.Event) -> None:
        async with connect(self.partner, self.code, "upload") as (reader, writer):
            block = os.urandom(BLOCK)
            writer.transport.set_write_buffer_limits(high=2 * BLOCK)

            async def arrived() -> None:
                """Counted where it arrives: what waits in this computer's buffers is not speed."""
                known = 0
                with contextlib.suppress(asyncio.IncompleteReadError, OSError):
                    while True:
                        total = int.from_bytes(await reader.readexactly(8), "big")
                        counter.add(total - known)
                        known = total

            listener = asyncio.create_task(arrived())
            try:
                while not stop.is_set():
                    writer.write(block)
                    await writer.drain()
            finally:
                listener.cancel()
