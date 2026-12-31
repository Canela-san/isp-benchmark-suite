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
from ispbench.cli.base import CliError, DbOption, console, tool_app
from ispbench.cli.scenarios import resolve_scenario
from ispbench.i18n import N_, tr
from ispbench.probes import IcmpBackend, IcmpUnavailableError, system_icmp
from ispbench.storage import Database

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
        raise CliError(tr("{exc}. Veja: ispbench doctor").format(exc=exc)) from exc


async def _address(host: str) -> str:
    from ispbench.probes import net

    name = host.strip().removeprefix("https://").removeprefix("http://").split("/")[0]
    found = await net.resolve(name)
    if not found:
        raise CliError(tr("não achei o endereço de “{host}”").format(host=host))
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
    for name in (tr("Servidor"), tr("Endereço")):
        table.add_column(name)
    for name in (tr("Site famoso"), tr("Site menos visitado"), tr("Sem resposta")):
        table.add_column(name, justify="right")
    for r in results:
        table.add_row(
            tr("[bold]{name}[/] (em uso)").format(name=r.name) if r.system else r.name,
            r.address,
            textfmt.ms(r.cached_ms),
            textfmt.ms(r.uncached_ms),
            tr("{lost} de {asked}").format(lost=r.lost, asked=r.asked) if r.lost else "",
        )
    console.print(table)
    for r in results:
        if r.redirects:
            console.print(
                tr("[yellow]![/] {name} responde por sites que não existem.").format(name=r.name)
            )
    if best is None:
        console.print(tr("O DNS em uso está bom: trocar não faria diferença que dê para sentir."))
    else:
        console.print(
            tr(
                "Vale trocar para o {name} ({address}): {ms} nos sites famosos e {ms2} "
                "nos menos visitados."
            ).format(
                name=best.name,
                address=best.address,
                ms=textfmt.ms(best.cached_ms),
                ms2=textfmt.ms(best.uncached_ms),
            )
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
        ("dns", tr("Achar o endereço (DNS)"), result.dns_ms),
        ("connect", tr("Conectar"), result.connect_ms),
        ("tls", tr("Combinar a criptografia"), result.tls_ms),
        ("http", tr("Receber o primeiro byte"), result.first_byte_ms),
    )
    for step, name, value in steps:
        if step == result.failed_at:
            console.print(f"[red]✗[/] {name}: {result.error}")
            raise typer.Exit(1)
        if value is not None:
            console.print(f"[green]✓[/] {name}: {textfmt.ms(value)}")
    console.print(
        tr("No ar, resposta {status}, em {ms} no total.").format(
            status=result.status, ms=textfmt.ms(result.total_ms)
        )
    )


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
            return False, None, tr("sem resposta: fechada por um firewall ou fora do ar")
        except ConnectionRefusedError:
            return False, None, tr("fechada: o servidor respondeu que ninguém atende nela")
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
    for name in (tr("Salto"), tr("Endereço"), tr("Perda"), tr("Média"), tr("Pior")):
        table.add_column(name, justify="left" if name == tr("Endereço") else "right")
    for hop in hops:
        table.add_row(
            str(hop.hop),
            hop.address or tr("não responde"),
            textfmt.pct(hop.loss_pct) if hop.address else "",
            textfmt.ms(hop.rtt_avg_ms) if hop.address else "",
            textfmt.ms(hop.rtt_worst_ms) if hop.address else "",
        )
    console.print(table)
    console.print(tr("Chegou ao destino.") if reached else tr("O destino não responde a ping."))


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
                console.print(
                    textfmt.ms(value) if value is not None else tr("[red]sem resposta[/]")
                )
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
            tr(
                "{sent} enviados, perda de {pct}. Mediana {ms}, p95 {ms2}, pior {ms3}, jitter "
                "{ms4}."
            ).format(
                sent=s.sent,
                pct=textfmt.pct(s.loss_pct),
                ms=textfmt.ms(s.p50_ms),
                ms2=textfmt.ms(s.p95_ms),
                ms3=textfmt.ms(s.max_ms),
                ms4=textfmt.ms(s.jitter_ms),
            )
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
        raise CliError(tr("o computador não está no Wi-Fi, e só ele ouve as redes em volta"))
    found = simulated_air() if context is None else netinfo.heard(context)
    if not found:
        raise CliError(
            tr(
                "o sistema não informou as redes em volta. No Windows, isto pede a permissão "
                "de Localização; no Linux, o NetworkManager"
            )
        )
    air = read_air(found)
    gateway = context.gateway_v4 if context is not None else "192.168.1.1"
    if as_json:
        _event("done", gateway=gateway, **dataclasses.asdict(air))
        return
    for band in air.bands:
        name = textfmt.number(band.band, 1 if band.band == 2.4 else 0)
        console.print(
            tr("[bold]{name} GHz[/]: {networks} redes de outras casas").format(
                name=name, networks=band.networks
            )
        )
        table = Table()
        for title in (tr("Canal"), tr("Redes"), tr("Mais forte")):
            table.add_column(title, justify="right")
        for busy in band.busy:
            here = tr(" (o seu)") if busy.channel == band.channel else ""
            table.add_row(f"{busy.channel}{here}", str(busy.networks),
                          f"{textfmt.number(busy.strongest_dbm, 0)} dBm")  # fmt: skip
        console.print(table)
        if band.now is None:
            continue
        if band.best is None:
            console.print(
                tr("O canal {channel} está bom: trocar não mudaria muito.").format(
                    channel=band.channel
                )
            )
        else:
            console.print(
                tr("Vale trocar do canal {channel} para o {to}.").format(
                    channel=band.channel, to=band.best.channel
                )
            )


@tool_app.command("mesh")
def tool_mesh(as_json: JsonOption = False, simulate: SimulateOption = False) -> None:
    """Acompanha o computador pela casa: em que aparelho do Wi-Fi ele está, e quanto a conexão
    para ao passar de um para outro."""
    from ispbench import netinfo
    from ispbench.analysis.air import RoamWatch

    context = netinfo.collect()
    gateway = context.gateway_v4 or context.gateway_v6
    if not simulate and (context.wifi is None or gateway is None):
        raise CliError(tr("o computador não está no Wi-Fi"))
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
                console.print(
                    tr("Passou do aparelho {before} para o {after}: {ms} sem resposta").format(
                        before=roam.before, after=roam.after, ms=textfmt.ms(roam.stopped_ms)
                    )
                )
            if as_json and not _event(
                "row", node=watch.node, signal=signal, ms=wait if answered else None,
                stuck=watch.stuck,
            ):  # fmt: skip
                return
            turn += 1
            await asyncio.sleep(max(0.0, LOOK_S - (time.monotonic() - start)))

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(work())


WAYS = ((N_("São Paulo"), "valve-gru"), (N_("o Google"), "google"), (N_("os EUA"), "aws-us"))
"""Targets of the catalog whose way says something: one close, one everywhere and one far."""


@tool_app.command("network")
def tool_network(
    scenario: Annotated[
        str, typer.Option("--scenario", "-s", help="Guarda o resultado neste cenário.")
    ] = "",
    db_path: DbOption = None,
    as_json: JsonOption = False,
    simulate: SimulateOption = False,
) -> None:
    """Diz se a operadora atrapalha: DNS que inventa, IPv6 quebrado, portas fechadas, e por quais
    redes os dados passam."""
    from ispbench.domain import NetworkCheck, new_id
    from ispbench.domain.clock import utc_now
    from ispbench.tools import interference as look

    async def work() -> dict[str, Any]:
        from ispbench import netinfo
        from ispbench.probes import net
        from ispbench.probes.route import probe_hops, summarize_hops
        from ispbench.targets import builtin_catalog

        context = netinfo.collect()
        server = context.dns_in_use or look.PUBLIC_DNS

        async def way(target_id: str) -> list[look.Hop]:
            found_at = await net.resolve(builtin_catalog().get(target_id).hosts[0])
            if not found_at:
                return []
            address = found_at[0]
            try:
                hops, _ = await probe_hops(system_icmp(), address, max_hops=MAX_HOPS, rounds=2,
                                           timeout=1.0)  # fmt: skip
            except IcmpUnavailableError, OSError:
                return []
            found = [h.address for h in summarize_hops(hops) if h.address]
            return await look.networks(found, server)

        dns_found, ipv6, ports, *routes = await asyncio.gather(
            look.check_dns(context.dns_in_use),
            look.check_ipv6(look.public_ipv6()),
            look.check_ports(net.resolve),
            *(way(target_id) for _, target_id in WAYS),
        )
        named = [(tr(name), hops) for (name, _), hops in zip(WAYS, routes, strict=True)]
        return look.as_data(dns_found, ipv6, ports, named)

    data = _simulated_check() if simulate else asyncio.run(work())
    if scenario:
        with Database.open(db_path) as db:
            whose = resolve_scenario(db, scenario)
            db.checks.save(NetworkCheck(id=new_id(), scenario_id=whose.id, at=utc_now(), data=data))
    if as_json:
        _event("done", data=data)
        return
    colors = {"ok": "[green]✓[/]", "note": "[cyan]i[/]", "bad": "[red]✗[/]"}
    for each in look.findings(data):
        console.print(f"{colors[each.level]} [bold]{each.title}.[/] {each.text}")
    for name, hops in look.ways(data):
        if hops:
            console.print(
                tr("Até {name}: ").format(name=name)
                + " → ".join(f"{h.name} ({h.country})" for h in hops)
            )


def _simulated_check() -> dict[str, Any]:
    from ispbench.tools import interference as look

    near = look.Hop(64500, "Operadora A", "BR")
    ports = {str(p.number): p.number != 25 for p in look.PORTS}
    return look.as_data(
        {"invents": True, "caught": False, "public": True}, "none", ports,
        [(tr("São Paulo"), [near, look.Hop(64501, tr("Ponto de troca"), "BR")]),
         (tr("o Google"), [near, look.Hop(15169, "Google LLC", "US")]),
         (tr("os EUA"), [near, look.Hop(64502, tr("Rede de trânsito"), "US"),
                  look.Hop(14618, "Amazon.com, Inc.", "US")])],
    )  # fmt: skip


def _simulated_world(kind: str) -> Any:
    """An evening of a home with a few stumbles of each sort, for the screen to show."""
    import random

    from ispbench.follow import World

    chance, began = random.Random(7), time.monotonic()  # noqa: S311 - made-up numbers

    async def echo(address: str) -> float | None:
        await asyncio.sleep(0)
        at = (time.monotonic() - began) % 90
        router = address == "192.0.2.1"
        base = 1.5 if router else 9.0 if address == "1.1.1.1" else 14.0
        if 30 <= at < 34:  # the Wi-Fi
            base += 180
        elif 55 <= at < 58 and not router:  # the ISP
            return None
        elif 75 <= at < 80 and address not in ("192.0.2.1", "1.1.1.1"):  # the server
            base += 160
        return base * chance.uniform(0.9, 1.15)

    def signal() -> float | None:
        return -79.0 if 27 <= (time.monotonic() - began) % 90 < 36 else -58.0

    name = tr("São Paulo") if kind == "game" else "Google"
    return World(echo=echo, router="192.0.2.1", server="203.0.113.7", server_name=name,
                 signal=signal, traffic=lambda: 0)  # fmt: skip


def _real_world(kind: str) -> Any:
    from ispbench import netinfo
    from ispbench.follow import ANSWER_S, World
    from ispbench.targets import Category, builtin_catalog

    context, icmp = netinfo.collect(), _icmp()

    async def echo(address: str) -> float | None:
        result = await icmp.echo(address, timeout=ANSWER_S)
        return result.rtt_us / 1000 if result.answered and result.rtt_us is not None else None

    games = [t for t in builtin_catalog().targets if t.category is Category.GAMES]
    server, name = ("8.8.8.8", "Google")
    if kind == "game" and games:
        server, name = games[0].hosts[0], tr("São Paulo")

    def signal() -> float | None:
        wifi = netinfo.wifi_now(context) if context.wifi is not None else None
        return None if wifi is None else wifi.rssi_dbm

    return World(
        echo=echo, router=context.gateway_v4 or context.gateway_v6, server=server,
        server_name=name, signal=signal,
        traffic=lambda: netinfo.interface_bytes(context.interface),
    )  # fmt: skip


@tool_app.command("follow")
def tool_follow(
    scenario: Annotated[
        str, typer.Option("--scenario", "-s", help="Título, id ou começo do id do cenário.")
    ],
    meeting: Annotated[
        bool, typer.Option("--meeting", help="Uma reunião, em vez de um jogo.")
    ] = False,
    minutes: Annotated[
        float, typer.Option("--minutes", help="Para sozinho depois disso.", min=0.1, max=480)
    ] = 240,
    title: Annotated[str, typer.Option("--title", help="Um nome para achar depois.")] = "",
    db_path: DbOption = None,
    as_json: JsonOption = False,
    simulate: SimulateOption = False,
) -> None:
    """Acompanha um jogo ou uma reunião e explica cada travada. Ctrl+C termina e guarda."""
    import threading

    from ispbench.analysis.sitting import Kind, unpacked
    from ispbench.follow import follow

    kind = Kind.MEETING if meeting else Kind.GAME
    world = _simulated_world(kind) if simulate else _real_world(kind)

    def tell(name: str, fields: dict[str, Any]) -> None:
        if as_json:
            _event(name, **fields)
        elif name == "stumble":
            console.print(f"[yellow]{textfmt.elapsed(fields['start'])}[/] {fields['text']}")

    with Database.open(db_path) as db:
        whose = resolve_scenario(db, scenario)

        async def work() -> Any:
            stop, loop = asyncio.Event(), asyncio.get_running_loop()

            def listen() -> None:
                # A line, or the app gone: both mean the end.
                sys.stdin.readline()
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(stop.set)

            if as_json:
                threading.Thread(target=listen, daemon=True).start()
            with contextlib.suppress(NotImplementedError, ValueError):
                import signal

                for number in (signal.SIGINT, signal.SIGTERM):
                    loop.add_signal_handler(number, stop.set)
            return await follow(db, whose.id, world, kind, stop, title=title,
                                most_s=60 * minutes, on_event=tell)  # fmt: skip

        made = asyncio.run(work())
    if as_json:
        _event("finished", session=None if made is None else made.id)
        return
    if made is None:
        console.print(tr("Foi curto demais para guardar: são precisos 30 segundos."))
        return
    console.print(unpacked(made.data).text)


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
    console.print(tr("{mbps} são {speed} MB/s.").format(mbps=textfmt.mbps(mbps), speed=speed))
    if gigabytes:
        wait = calc.download_seconds(gigabytes, mbps)
        console.print(f"{textfmt.number(gigabytes, 1)} GB levam {textfmt.seconds(wait)}.")
