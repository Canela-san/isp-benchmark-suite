"""``ispbench serve`` and the runs against it: the home network without the ISP in the way."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

import typer

from ispbench.cli.base import CliError, app, console
from ispbench.domain import Medium
from ispbench.i18n import N_, tr
from ispbench.lan import protocol
from ispbench.lan.client import LanSpeed, Partner, PartnerEcho, connect, discover
from ispbench.lan.protocol import LanError
from ispbench.lan.server import LanServer

MEDIUM_WARNING = N_(
    "Este computador está no Wi-Fi. O resultado vai misturar os dois lados: para medir só o Wi-Fi "
    "do outro computador, ligue este ao roteador por cabo."
)


@app.command()
def serve(
    port: Annotated[
        int, typer.Option("--port", help="Porta TCP e UDP.", min=0, max=65535)
    ] = protocol.PORT,
    as_json: Annotated[
        bool, typer.Option("--json", hidden=True, help="Um evento JSON por linha.")
    ] = False,
    control: Annotated[bool, typer.Option("--control", hidden=True)] = False,
) -> None:
    """Liga este computador como parceiro: outro computador da casa mede o Wi-Fi contra ele.

    Só funciona dentro da sua rede, só com o código mostrado, e desliga sozinho se for esquecido.
    """
    from ispbench import netinfo

    kind = netinfo.collect().iface_kind
    medium = None if kind is None else str(kind)

    def show(event: dict[str, Any]) -> None:
        if as_json:
            with contextlib.suppress(OSError, ValueError):
                sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            return
        match event["event"]:
            case "serving":
                code = event["code"]
                console.print(
                    tr("Código: [bold]{code} {code2}[/]").format(code=code[:3], code2=code[3:])
                )
                console.print(
                    tr("No outro computador: ispbench run --profile lan --code {code}").format(
                        code=code
                    )
                )
                console.print(tr("Ctrl+C desliga."), style="dim")
            case "client":
                console.print(tr("Atendendo {address}…").format(address=event["address"]))
            case "wrong_code":
                console.print(
                    tr("[yellow]Código errado vindo de {address}[/]").format(
                        address=event["address"]
                    )
                )
            case "stopped" if event["reason"] == "wrong_codes":
                console.print(tr("[red]Desliguei: muitos códigos errados.[/]"))
            case "stopped":
                console.print(tr("Desliguei: ninguém usou por um bom tempo."))

    async def work() -> None:
        server = LanServer(port=port, medium=medium, sink=show)
        if control:
            _stop_when_the_window_closes(asyncio.get_running_loop(), server)
        await server.run()

    if kind is Medium.WIFI and not as_json:
        console.print(f"[yellow]![/] {tr(MEDIUM_WARNING)}")
    try:
        asyncio.run(work())
    except LanError as exc:
        raise CliError(str(exc), code=4) from exc
    except KeyboardInterrupt:
        console.print(tr("Desligado."))


def _stop_when_the_window_closes(loop: asyncio.AbstractEventLoop, server: LanServer) -> None:
    """Any line, or the end of the input, turns the server off: unlike a measurement, it must not
    outlive the window that started it."""

    def watch() -> None:
        sys.stdin.readline()
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(server.stopped.set)

    threading.Thread(target=watch, name="ispbench-control", daemon=True).start()


async def find_partner(address: str | None) -> Partner:
    """The one named (``192.168.0.10`` or ``192.168.0.10:47815``), or the only one around."""
    if address:
        host, _, port = address.partition(":")
        known = [p for p in await discover(0.6, [host]) if p.address == host]
        if known and not port:
            return known[0]
        try:
            return Partner(host, int(port) if port else protocol.PORT)
        except ValueError:
            raise LanError(
                tr("“{address}” não é um endereço como 192.168.0.10").format(address=address)
            ) from None
    found = await discover()
    if not found:
        raise LanError(
            tr(
                "não achei nenhum parceiro na rede. No outro computador, rode: ispbench serve. "
                "Se ele já está ligado, informe o endereço com --partner"
            )
        )
    if len(found) > 1:
        names = ", ".join(f"{p.name} ({p.address})" for p in found)
        raise LanError(
            tr("há mais de um parceiro; escolha com --partner: {names}").format(names=names)
        )
    return found[0]


@asynccontextmanager
async def partner_session(
    address: str | None, code: str
) -> AsyncIterator[tuple[LanSpeed, PartnerEcho]]:
    """The partner, already sure of the code: a wrong one is told before measuring anything."""
    clean = protocol.clean_code(code)
    if len(clean) != protocol.CODE_DIGITS:
        raise LanError(tr("o código tem {n} números, como 482 913").format(n=protocol.CODE_DIGITS))
    partner = await find_partner(address)
    async with connect(partner, clean, "echo"):
        pass
    echo = PartnerEcho(partner, clean)
    await echo.open()
    try:
        yield LanSpeed(partner, clean), echo
    finally:
        await echo.close()
