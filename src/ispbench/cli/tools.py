"""``ispbench tool``: one question, one answer, nothing kept. The app calls the same commands with
``--json`` and reads one event per line."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import sys
import time
from typing import Annotated, Any

import typer
from rich.table import Table

from ispbench import textfmt
from ispbench.analysis.stats import summarize_rtts
from ispbench.cli.base import CliError, console, tool_app
from ispbench.probes import IcmpBackend, IcmpUnavailableError, system_icmp

JsonOption = Annotated[bool, typer.Option("--json", help="Um evento JSON por linha.")]
MAX_HOPS = 30


def _event(kind: str, /, **fields: Any) -> bool:
    """``False`` when nobody is reading anymore (the app closed)."""
    try:
        sys.stdout.write(json.dumps({"event": kind, **fields}, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except OSError, ValueError:
        return False
    return True


def _icmp() -> IcmpBackend:
    try:
        return system_icmp()
    except IcmpUnavailableError as exc:
        raise CliError(f"{exc}. Veja: ispbench doctor") from exc


async def _address(host: str) -> str:
    from ispbench.probes import net

    name = host.strip().removeprefix("https://").removeprefix("http://").split("/")[0]
    found = await net.resolve(name)
    if not found:
        raise CliError(f"não achei o endereço de “{host}”")
    return found[0]


@tool_app.command("dns")
def tool_dns(as_json: JsonOption = False) -> None:
    """Compara o DNS que este computador usa com o Cloudflare, o Google e o Quad9."""
    from ispbench import netinfo
    from ispbench.tools import dns

    mine = netinfo.collect().dns_in_use
    results = asyncio.run(
        dns.compare(mine, on_result=(lambda r: _event("row", **r.as_dict())) if as_json else None)
    )
    best = dns.best_change(results)
    if as_json:
        _event("done", best=best.address if best else None, name=best.name if best else None)
        return
    table = Table()
    for name in ("Servidor", "Endereço"):
        table.add_column(name)
    for name in ("Site famoso", "Site menos visitado", "Sem resposta"):
        table.add_column(name, justify="right")
    for r in results:
        table.add_row(
            f"[bold]{r.name}[/] (em uso)" if r.system else r.name,
            r.address,
            textfmt.ms(r.cached_ms),
            textfmt.ms(r.uncached_ms),
            f"{r.lost} de {r.asked}" if r.lost else "",
        )
    console.print(table)
    for r in results:
        if r.redirects:
            console.print(f"[yellow]![/] {r.name} responde por sites que não existem.")
    if best is None:
        console.print("O DNS em uso está bom: trocar não faria diferença que dê para sentir.")
    else:
        console.print(
            f"Vale trocar para o {best.name} ({best.address}): {textfmt.ms(best.cached_ms)} nos "
            f"sites famosos e {textfmt.ms(best.uncached_ms)} nos menos visitados."
        )


@tool_app.command("site")
def tool_site(
    address: Annotated[str, typer.Argument(help="Ex.: globo.com ou https://site.com:8443")],
    as_json: JsonOption = False,
) -> None:
    """Diz se um site está no ar e quanto demora cada etapa para abrir."""
    from ispbench.tools import web

    try:
        place = web.parse_address(address)
    except ValueError as exc:
        raise CliError(str(exc)) from exc
    result = asyncio.run(web.check(place))
    if as_json:
        _event("done", **result.as_dict())
        return
    steps = (
        ("dns", "Achar o endereço (DNS)", result.dns_ms),
        ("connect", "Conectar", result.connect_ms),
        ("tls", "Combinar a criptografia", result.tls_ms),
        ("http", "Receber o primeiro byte", result.first_byte_ms),
    )
    for step, name, value in steps:
        if step == result.failed_at:
            console.print(f"[red]✗[/] {name}: {result.error}")
            raise typer.Exit(1)
        if value is not None:
            console.print(f"[green]✓[/] {name}: {textfmt.ms(value)}")
    console.print(f"No ar, resposta {result.status}, em {textfmt.ms(result.total_ms)} no total.")


@tool_app.command("port")
def tool_port(
    host: Annotated[str, typer.Argument(help="Nome ou endereço.")],
    port: Annotated[int, typer.Argument(help="Porta TCP.", min=1, max=65535)],
    as_json: JsonOption = False,
) -> None:
    """Diz se um servidor atende numa porta TCP."""

    async def work() -> tuple[bool, float | None, str]:
        address = await _address(host)
        start = time.perf_counter()
        try:
            async with asyncio.timeout(5):
                _, writer = await asyncio.open_connection(address, port)
        except TimeoutError:
            return False, None, "sem resposta: fechada por um firewall ou fora do ar"
        except ConnectionRefusedError:
            return False, None, "fechada: o servidor respondeu que ninguém atende nela"
        except OSError as exc:
            return False, None, exc.strerror or str(exc)
        elapsed = (time.perf_counter() - start) * 1000
        writer.close()
        return True, round(elapsed, 1), "aberta"

    is_open, elapsed, text = asyncio.run(work())
    if as_json:
        _event("done", open=is_open, ms=elapsed, text=text)
    else:
        mark = "[green]✓[/]" if is_open else "[red]✗[/]"
        detail = f" ({textfmt.ms(elapsed)})" if elapsed is not None else ""
        console.print(f"{mark} {host}:{port} {text}{detail}")
    if not is_open:
        raise typer.Exit(1)


@tool_app.command("route")
def tool_route(
    host: Annotated[str, typer.Argument(help="Nome ou endereço.")] = "1.1.1.1",
    as_json: JsonOption = False,
) -> None:
    """Mostra o caminho até um servidor, salto a salto, com o tempo e a perda de cada um."""
    from ispbench.probes.route import address_class, probe_hops, summarize_hops

    async def work() -> tuple[list[Any], bool]:
        address = await _address(host)
        hops, reached = await probe_hops(_icmp(), address, max_hops=MAX_HOPS, rounds=5, timeout=1.5)
        return list(summarize_hops(hops)), reached

    hops, reached = asyncio.run(work())
    if as_json:
        for hop in hops:
            kind = address_class(hop.address)
            _event("row", **dataclasses.asdict(hop), kind=kind)
        _event("done", reached=reached)
        return
    table = Table()
    for name in ("Salto", "Endereço", "Perda", "Média", "Pior"):
        table.add_column(name, justify="left" if name == "Endereço" else "right")
    for hop in hops:
        table.add_row(
            str(hop.hop),
            hop.address or "não responde",
            textfmt.pct(hop.loss_pct) if hop.address else "",
            textfmt.ms(hop.rtt_avg_ms) if hop.address else "",
            textfmt.ms(hop.rtt_worst_ms) if hop.address else "",
        )
    console.print(table)
    console.print("Chegou ao destino." if reached else "O destino não responde a ping.")


@tool_app.command("ping")
def tool_ping(
    host: Annotated[str, typer.Argument(help="Nome ou endereço.")] = "1.1.1.1",
    count: Annotated[
        int, typer.Option("--count", "-c", help="Quantos; 0 vai até você parar.", min=0)
    ] = 20,
    as_json: JsonOption = False,
) -> None:
    """Um ping por segundo, com a mediana, os piores momentos e a perda no fim."""
    samples: list[int | None] = []

    async def work() -> None:
        address = await _address(host)
        icmp = _icmp()
        if as_json:
            _event("start", address=address)
        while count == 0 or len(samples) < count:
            start = time.monotonic()
            result = await icmp.echo(address, timeout=1.0)
            samples.append(result.rtt_us if result.answered else None)
            value = None if samples[-1] is None else samples[-1] / 1000
            if as_json:
                if not _event("row", ms=value):
                    return
            else:
                console.print(textfmt.ms(value) if value is not None else "[red]sem resposta[/]")
            if count == 0 or len(samples) < count:
                await asyncio.sleep(max(0.0, 1.0 - (time.monotonic() - start)))

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(work())
    s = summarize_rtts(samples)
    if as_json:
        _event("done", sent=s.sent, loss_pct=s.loss_pct, p50_ms=s.p50_ms, p95_ms=s.p95_ms)
        return
    if s.sent:
        console.print(
            f"{s.sent} enviados, perda de {textfmt.pct(s.loss_pct)}. Mediana "
            f"{textfmt.ms(s.p50_ms)}, p95 {textfmt.ms(s.p95_ms)}, pior {textfmt.ms(s.max_ms)}, "
            f"jitter {textfmt.ms(s.jitter_ms)}."
        )


SimulateOption = Annotated[bool, typer.Option("--simulate", hidden=True)]
LOOK_S = 0.25
"""How often the card is asked which device it is on, during a walk."""


@tool_app.command("channels")
def tool_channels(as_json: JsonOption = False, simulate: SimulateOption = False) -> None:
    """Mostra os canais de Wi-Fi em volta e diz se vale trocar o do roteador."""
    from ispbench import netinfo
    from ispbench.analysis.air import read_air
    from ispbench.simnet import simulated_air

    context = netinfo.collect() if not simulate else None
    if context is not None and context.wifi is None:
        raise CliError("o computador não está no Wi-Fi, e só ele ouve as redes em volta")
    found = simulated_air() if context is None else netinfo.heard(context)
    if not found:
        raise CliError("o sistema não informou as redes em volta. No Windows, isto pede a "
                       "permissão de Localização; no Linux, o NetworkManager")  # fmt: skip
    air = read_air(found)
    gateway = context.gateway_v4 if context is not None else "192.168.1.1"
    if as_json:
        _event("done", gateway=gateway, **dataclasses.asdict(air))
        return
    for band in air.bands:
        name = textfmt.number(band.band, 1 if band.band == 2.4 else 0)
        console.print(f"[bold]{name} GHz[/]: {band.networks} redes de outras casas")
        table = Table()
        for title in ("Canal", "Redes", "Mais forte"):
            table.add_column(title, justify="right")
        for busy in band.busy:
            here = " (o seu)" if busy.channel == band.channel else ""
            table.add_row(f"{busy.channel}{here}", str(busy.networks),
                          f"{textfmt.number(busy.strongest_dbm, 0)} dBm")  # fmt: skip
        console.print(table)
        if band.now is None:
            continue
        if band.best is None:
            console.print(f"O canal {band.channel} está bom: trocar não mudaria muito.")
        else:
            console.print(f"Vale trocar do canal {band.channel} para o {band.best.channel}.")


@tool_app.command("mesh")
def tool_mesh(as_json: JsonOption = False, simulate: SimulateOption = False) -> None:
    """Acompanha o computador pela casa: em que aparelho do Wi-Fi ele está, e quanto a conexão
    para ao passar de um para outro."""
    from ispbench import netinfo
    from ispbench.analysis.air import RoamWatch

    context = netinfo.collect()
    gateway = context.gateway_v4 or context.gateway_v6
    if not simulate and (context.wifi is None or gateway is None):
        raise CliError("o computador não está no Wi-Fi")
    watch = RoamWatch()
    began = time.monotonic()

    def look(turn: int) -> tuple[str | None, float | None, float | None]:
        if simulate:
            return _simulated_walk(turn)
        wifi = netinfo.wifi_now(context)
        if wifi is None:
            return None, None, None
        around = netinfo.heard(context, scan=False) if turn % 20 == 0 else None
        louder = max((h.signal_dbm for h in around or () if h.mine and not h.connected),
                     default=None)  # fmt: skip
        return wifi.bssid, wifi.rssi_dbm, louder

    async def work() -> None:
        icmp = None if simulate else _icmp()
        turn, louder = 0, None
        while True:
            start = time.monotonic()
            bssid, signal, found = await asyncio.to_thread(look, turn)
            louder = found if found is not None else louder
            watch.seen(time.monotonic() - began, bssid, signal, louder)
            if icmp is None:
                answered, wait = True, 4.0
            else:
                result = await icmp.echo(str(gateway), timeout=1.0)
                answered, wait = result.answered, (result.rtt_us or 0) / 1000
            roam = watch.answered(time.monotonic() - began) if answered else None
            if roam is not None and as_json:
                _event("roam", **dataclasses.asdict(roam))
            elif roam is not None:
                console.print(f"Passou do aparelho {roam.before} para o {roam.after}: "
                              f"{textfmt.ms(roam.stopped_ms)} sem resposta")  # fmt: skip
            if as_json and not _event(
                "row", node=watch.node, signal=signal, ms=wait if answered else None,
                stuck=watch.stuck,
            ):  # fmt: skip
                return
            turn += 1
            await asyncio.sleep(max(0.0, LOOK_S - (time.monotonic() - start)))

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(work())


def _simulated_walk(turn: int) -> tuple[str, float, float | None]:
    """Away from a device and into the reach of another, that the computer takes long to join."""
    step = turn % 160
    if step < 100:
        return "02:00:00:00:00:01", -48.0 - step * 0.32, -52.0 if step > 40 else None
    return "02:00:00:00:00:02", -50.0 - (step - 100) * 0.1, None


@tool_app.command("calc")
def tool_calc(
    mbps: Annotated[float, typer.Argument(help="Velocidade em Mbps.", min=0.01)],
    gigabytes: Annotated[
        float | None, typer.Option("--file", help="Tamanho de um arquivo, em GB.", min=0)
    ] = None,
) -> None:
    """Converte Mbps em MB/s e diz quanto demora baixar um arquivo."""
    from ispbench.tools import calc

    speed = textfmt.number(calc.megabytes_per_second(mbps), 1)
    console.print(f"{textfmt.mbps(mbps)} são {speed} MB/s.")
    if gigabytes:
        wait = calc.download_seconds(gigabytes, mbps)
        console.print(f"{textfmt.number(gigabytes, 1)} GB levam {textfmt.seconds(wait)}.")
