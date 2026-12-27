"""Runs inside a network of its own (``unshare -Urn``), with two cards to the same router, and
says through which one each kind of traffic went. Used by ``test_two_connections.py``.

Nothing leaves the computer: the router and the "internet" behind it are another namespace.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

FAR_AWAY = "203.0.113.9"
CARDS = ("cable0", "radio0")

SERVER = r"""
import socket, threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import dns.message

class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"x" * 300_000)
    def log_message(self, *args): pass

names = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
names.bind(("203.0.113.9", 53))
def answer():
    while True:
        data, who = names.recvfrom(4096)
        names.sendto(dns.message.make_response(dns.message.from_wire(data)).to_wire(), who)
threading.Thread(target=answer, daemon=True).start()
server = HTTPServer(("203.0.113.9", 8080), Page)
print("ready", flush=True)
server.serve_forever()
"""


def ip(*words: str) -> None:
    subprocess.run(["ip", *words], check=True)


def received() -> dict[str, int]:
    lines = Path("/proc/net/dev").read_text().splitlines()
    found = {line.split(":")[0].strip(): line.split(":")[1].split() for line in lines[2:]}
    return {card: int(found[card][1]) for card in CARDS}


def build() -> list[subprocess.Popen[str]]:
    router = subprocess.Popen(["unshare", "-n", "sh", "-c", "echo up; exec sleep 30"],
                              stdout=subprocess.PIPE, text=True)  # fmt: skip
    assert router.stdout is not None
    router.stdout.readline()
    there = ["nsenter", "-t", str(router.pid), "-n"]
    ip("link", "set", "lo", "up")
    for number, card in enumerate(CARDS):
        ip("link", "add", card, "type", "veth", "peer", "name", f"port{number}",
           "netns", str(router.pid))  # fmt: skip
    subprocess.run(
        [*there, "sh", "-ec", f"""
         ip link set lo up; ip link add home type bridge
         for port in port0 port1; do ip link set $port master home; ip link set $port up; done
         ip addr add 192.168.50.1/24 dev home; ip link set home up
         ip addr add {FAR_AWAY}/32 dev lo"""],
        check=True,
    )  # fmt: skip
    for number, card in enumerate(CARDS, start=1):
        ip("addr", "add", f"192.168.50.{number}0/24", "dev", card)
        ip("link", "set", card, "up")
        ip("route", "add", "default", "via", "192.168.50.1", "dev", card,
           "metric", str(number * 100))  # fmt: skip
    # Ping without privileges, like on a normal desktop; loose reverse path, as systemd sets it.
    Path("/proc/sys/net/ipv4/ping_group_range").write_text("0 0")
    Path("/proc/sys/net/ipv4/conf/all/rp_filter").write_text("2")
    server = subprocess.Popen([*there, sys.executable, "-c", SERVER], stdout=subprocess.PIPE,
                              text=True)  # fmt: skip
    assert server.stdout is not None
    server.stdout.readline()
    return [server, router]


def main() -> None:
    import httpx

    from ispbench.domain import Medium
    from ispbench.egress import Link, can_choose, run, through
    from ispbench.netinfo.linux import default_routes_v4
    from ispbench.probes import net, system_icmp

    async def ping() -> bool:
        icmp = system_icmp()
        return all([(await icmp.echo(FAR_AWAY)).answered for _ in range(5)])

    async def connect() -> bool:
        return all([(await net.tcp_connect(FAR_AWAY, 8080)).answered for _ in range(5)])

    async def names() -> bool:
        return all([(await net.dns_query(FAR_AWAY, "example.com")).answered for _ in range(5)])

    async def page() -> bool:
        async with httpx.AsyncClient() as client:
            return len((await client.get(f"http://{FAR_AWAY}:8080/")).content) == 300_000

    kinds = {"ping": ping, "connect": connect, "names": names, "page": page}
    links: dict[str, Link | None] = {
        "cable0": Link("cable0", Medium.ETHERNET),
        "radio0": Link("radio0", Medium.WIFI),
        "system": None,
    }
    said: dict[str, dict[str, object]] = {}
    for name, link in links.items():
        said[name] = {}
        for kind, work in kinds.items():
            before = received()
            with through(link):
                answered = run(work())
            after = received()
            # The router's own questions ("who has this address?") reach both cards: a few bytes.
            grew = {card: after[card] - before[card] for card in CARDS}
            most = max(grew.values())
            used = [card for card in CARDS if grew[card] > most / 2]
            said[name][kind] = [answered, used]
    print(
        json.dumps(
            {
                "routes": [r[0] for r in default_routes_v4()],
                "can": [can_choose(link) for link in links.values() if link],
                "said": said,
            }
        )
    )


if __name__ == "__main__":
    processes = build()
    try:
        main()
    finally:
        for process in processes:
            process.kill()
