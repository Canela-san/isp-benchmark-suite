"""Whether the ISP gets in the way (docs/metodologia.md, "Caminho e interferência"): made-up DNS
answers, questions caught on the way, a broken IPv6, closed ports, and which networks the data goes
through.

It runs when the person asks, and what it finds is kept with the scenario. No address of the person,
nor of the routers on the way, is in it: only the networks' numbers and names, which are public.
"""

from __future__ import annotations

import asyncio
import ipaddress
import secrets
import socket
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

import dns.asyncquery
import dns.exception
import dns.message
import dns.rcode
import dns.rdatatype

from ispbench.i18n import N_, tr

NOBODY = "192.0.2.53"
"""An address of the documentation range (RFC 5737): no DNS server lives there. An answer from it
was made up by someone on the way."""
PUBLIC_DNS = "1.1.1.1"
CYMRU = "cymru.com"
"""Team Cymru tells, over DNS, which network an address belongs to."""
WAIT_S = 3.0
V4, V6 = "1.1.1.1", "2606:4700:4700::1111"


@dataclass(frozen=True, slots=True)
class Port:
    number: int
    host: str
    name: str
    about: str
    usual: bool = False
    """Closed by most ISPs of Brazil, on purpose and by agreement."""


PORTS = (
    Port(25, "gmail-smtp-in.l.google.com", N_("E-mail entre servidores"),
         N_("Fechada em quase toda casa do Brasil, contra spam. É o esperado."), usual=True),
    Port(587, "smtp.gmail.com", N_("Enviar e-mail por programa"),
         N_("Usada pelo Outlook, Thunderbird e parecidos.")),
    Port(993, "imap.gmail.com", N_("Receber e-mail por programa"),
         N_("Usada pelo Outlook, Thunderbird e parecidos.")),
    Port(22, "github.com", N_("SSH"), N_("Usada por quem programa ou cuida de servidores.")),
    Port(853, "1.1.1.1", N_("DNS com criptografia"),
         N_("Usada pelo “DNS privado” do Android.")),
    Port(443, "www.cloudflare.com", N_("Sites"), N_("Sem ela, nada abre.")),
)  # fmt: skip
"""Well-known servers on the port each of them really uses: nothing is sent, only opened."""


@dataclass(frozen=True, slots=True)
class Hop:
    """A network on the way."""

    asn: int
    name: str
    country: str


Ask = Callable[[str, str, str], Awaitable[tuple[int | None, list[str]]]]
"""``(server, name, kind)`` to the code of the answer, and the answer. ``None``: nobody answered."""


async def ask(server: str, name: str, kind: str) -> tuple[int | None, list[str]]:
    query = dns.message.make_query(name, dns.rdatatype.from_text(kind))
    try:
        found = await dns.asyncquery.udp(query, server, timeout=WAIT_S, ignore_unexpected=True)
    except dns.exception.DNSException, OSError:
        return None, []
    wanted = dns.rdatatype.from_text(kind)
    texts = [item.to_text().strip('"') for rrset in found.answer if rrset.rdtype == wanted
             for item in rrset]  # fmt: skip
    return int(found.rcode()), texts


async def opens(address: str, port: int) -> bool | None:
    """Whether a connection opens. ``None``: this computer has no way there at all."""
    from ispbench.probes.base import ReplyKind
    from ispbench.probes.net import tcp_connect

    found = await tcp_connect(address, port, timeout=WAIT_S)
    if found.kind is ReplyKind.UNREACHABLE:
        return None
    return found.kind is ReplyKind.REPLY


# --- DNS ------------------------------------------------------------------------------------------


def made_up() -> str:
    """A name nobody registered."""
    return f"ispbench-{secrets.token_hex(8)}.com"


async def check_dns(in_use: str | None, asker: Ask = ask) -> dict[str, Any]:
    """``invents``: the DNS in use answers with an address for what does not exist. ``caught``:
    someone on the way answers for a server that is not there."""
    invents = None
    if in_use:
        code, found = await asker(in_use, made_up(), "A")
        if code is not None:
            invents = code == dns.rcode.NOERROR and bool(found)
    nobody, _ = await asker(NOBODY, "example.com", "A")
    public, _ = await asker(PUBLIC_DNS, "example.com", "A")
    return {"invents": invents, "caught": nobody is not None, "public": public is not None}


# --- IPv6 -----------------------------------------------------------------------------------------


def public_ipv6() -> bool:
    """Whether this computer has an IPv6 address of the internet. Nothing is sent: the system only
    says which address it would use. A router may announce itself without giving any."""
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as sock:
            sock.connect((V6, 443))
            mine = str(sock.getsockname()[0]).partition("%")[0]
        return ipaddress.ip_address(mine).is_global
    except OSError, ValueError:
        return False


async def check_ipv6(has_address: bool, connect: Callable[..., Awaitable[bool | None]] = opens
                     ) -> str:  # fmt: skip
    """``works``, ``none`` or ``broken``: the network gives an address, and nothing goes through."""
    if not has_address:
        return "none"
    tries = [await connect(V6, 443) for _ in range(2)]
    return "works" if any(tries) else "broken"


# --- ports ----------------------------------------------------------------------------------------


async def check_ports(resolve: Callable[[str], Awaitable[list[str]]],
                      connect: Callable[..., Awaitable[bool | None]] = opens
                      ) -> dict[str, bool | None]:  # fmt: skip
    """``None`` where the server's name was not found: that says nothing about the port."""

    async def one(port: Port) -> bool | None:
        addresses = await resolve(port.host)
        if not addresses:
            return None
        for address in addresses[:2]:
            if await connect(address, port.number):
                return True
        return False

    found = await asyncio.gather(*(one(p) for p in PORTS))
    return {str(p.number): f for p, f in zip(PORTS, found, strict=True)}


# --- the networks on the way ----------------------------------------------------------------------


def _reversed(address: str) -> str:
    ip = ipaddress.ip_address(address)
    if ip.version == 4:
        return ".".join(reversed(address.split("."))) + ".origin.asn." + CYMRU
    return ".".join(reversed(ip.exploded.replace(":", ""))) + ".origin6.asn." + CYMRU


async def networks(addresses: Sequence[str], server: str, asker: Ask = ask) -> list[Hop]:
    """The networks these addresses belong to, in order, each one once in a row."""
    public = [a for a in addresses if ipaddress.ip_address(a).is_global]
    answers = await asyncio.gather(*(asker(server, _reversed(a), "TXT") for a in public))
    numbers: list[tuple[int, str]] = []
    for _, texts in answers:
        if not texts:
            continue
        parts = [p.strip() for p in texts[0].split("|")]
        if len(parts) >= 3 and (first := parts[0].split(" ")[0]).isdigit():
            found = int(first), parts[2][:2]
            if not numbers or numbers[-1][0] != found[0]:
                numbers.append(found)
    names = await asyncio.gather(
        *(asker(server, f"AS{asn}.asn.{CYMRU}", "TXT") for asn, _ in numbers)
    )
    hops = []
    for (asn, country), (_, texts) in zip(numbers, names, strict=True):
        raw = texts[0].split("|")[-1].strip() if texts else f"AS{asn}"
        hops.append(Hop(asn, tidy(raw), country))
    return hops


def tidy(name: str) -> str:
    """``CLOUDFLARENET - Cloudflare, Inc., US`` to ``Cloudflare, Inc.``"""
    head, _, tail = name.partition(" - ")
    text = tail or head
    if len(text) > 4 and text[-4:-2] == ", ":
        text = text[:-4]
    return " ".join(text.split())[:60]


# --- what it says ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Finding:
    key: str
    level: str
    """``ok``, ``note`` (as expected, or good to know) or ``bad``."""
    title: str
    text: str


def findings(data: Mapping[str, Any]) -> list[Finding]:
    """In words, the problems first."""
    made = []
    found = data.get("dns", {})
    if found.get("invents"):
        made.append(Finding("dns", "bad", tr("O DNS inventa endereços"), tr(
            "Ele responde até por sites que não existem, em geral para mostrar propaganda. Trocar "
            "de DNS resolve: veja em Ferramentas."
        )))  # fmt: skip
    elif found.get("invents") is False:
        made.append(Finding("dns", "ok", tr("O DNS é honesto"),
                            tr("Ele diz quando um site não existe.")))  # fmt: skip
    if found.get("caught"):
        made.append(Finding("caught", "bad", tr("Alguém responde pelos outros DNS"), tr(
            "Uma pergunta feita a um endereço sem servidor nenhum teve resposta. A operadora ou o "
            "roteador desvia as consultas: trocar de DNS não adianta, a menos que ele tenha "
            "criptografia."
        )))  # fmt: skip
    elif found.get("public") is False:
        made.append(Finding("caught", "bad", tr("Outros DNS não respondem"), tr(
            "O da Cloudflare não respondeu. Pode ser um bloqueio, ou o servidor fora do ar: "
            "confira de novo mais tarde."
        )))  # fmt: skip
    else:
        made.append(Finding("caught", "ok", tr("Dá para usar outro DNS"),
                            tr("Ninguém desvia as consultas no caminho.")))  # fmt: skip
    texts = {
        "works": ("ok", tr("O IPv6 funciona"), tr("Sites e jogos podem usar os dois endereços.")),
        "none": ("note", tr("Sem IPv6"), tr(
            "A operadora ou o roteador não oferece. Tudo funciona pelo IPv4, em geral com um "
            "endereço dividido entre vizinhos."
        )),
        "broken": ("bad", tr("O IPv6 está quebrado"), tr(
            "O computador ganhou um endereço, e nada passa por ele. Os sites demoram a abrir, "
            "porque tentam por ali primeiro. Reinicie o roteador; se continuar, desligue o IPv6 "
            "nele e avise a operadora."
        )),
    }  # fmt: skip
    if (v6 := data.get("ipv6")) in texts:
        made.append(Finding("ipv6", *texts[v6]))
    ports = data.get("ports", {})
    closed = [p for p in PORTS if ports.get(str(p.number)) is False]
    odd = [p for p in closed if not p.usual]
    if odd:
        names = ", ".join(f"{tr(p.name)} ({p.number})" for p in odd)
        made.append(Finding("ports", "bad", tr("Há portas fechadas"), tr(
            "Não abriram: {names}. Pode ser a operadora, o roteador ou um antivírus."
        ).format(names=names)))  # fmt: skip
    elif ports:
        made.append(Finding("ports", "ok", tr("As portas comuns estão abertas"),
                            tr("E-mail, SSH e DNS com criptografia passam.")))  # fmt: skip
    if any(p.usual for p in closed):
        made.append(Finding("port25", "note", tr("A porta 25 está fechada, como se espera"),
                            tr(PORTS[0].about)))  # fmt: skip
    order = {"bad": 0, "note": 1, "ok": 2}
    return sorted(made, key=lambda f: order[f.level])


def ways(data: Mapping[str, Any]) -> list[tuple[str, list[Hop]]]:
    """The networks on the way to each place."""
    made = []
    for way in data.get("ways", ()):
        hops = [Hop(int(h["asn"]), str(h["name"]), str(h["country"])) for h in way.get("hops", ())]
        made.append((str(way.get("to", "")), hops))
    return made


def as_data(dns_found: Mapping[str, Any], ipv6: str, ports: Mapping[str, bool | None],
            found: Sequence[tuple[str, Sequence[Hop]]]) -> dict[str, Any]:  # fmt: skip
    return {
        "dns": dict(dns_found), "ipv6": ipv6, "ports": dict(ports),
        "ways": [{"to": name, "hops": [asdict(h) for h in hops]} for name, hops in found],
    }  # fmt: skip


__all__ = ["PORTS", "Finding", "Hop", "as_data", "check_dns", "check_ipv6", "check_ports",
           "findings", "networks", "public_ipv6", "tidy", "ways"]  # fmt: skip
