"""The single-purpose tools, against servers on this machine or answers made up here."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from ispbench.cli import main
from ispbench.probes.net import DNS_NAMES
from ispbench.tools import calc, dns, web
from ispbench.tools.dns import Answer, ServerResult
from ispbench.tools.web import Place

HOME = "127.0.0.1"


# --- DNS ------------------------------------------------------------------------------------------


def servers(
    times: dict[str, tuple[float, float]], *, liars: tuple[str, ...] = ()
) -> Callable[[str, str, float], Awaitable[Answer]]:
    """Answers in ``(known, new)`` milliseconds per server; the others stay silent."""

    async def asker(server: str, name: str, timeout: float) -> Answer:
        if server not in times:
            return Answer(None)
        known, new = times[server]
        if name in DNS_NAMES:
            return Answer(known, 0, 1)
        if name.endswith(".com") and name.count(".") == 1:
            return Answer(new, 0, 1) if server in liars else Answer(new, 3)
        return Answer(new, 3)

    return asker


def compare(mine: str, times: dict[str, tuple[float, float]], **options: Any) -> list[ServerResult]:
    return asyncio.run(dns.compare(mine, asker=servers(times, **options)))


def test_a_slower_dns_is_worth_changing() -> None:
    found = compare("10.0.0.1", {"10.0.0.1": (48.0, 60.0), "1.1.1.1": (6.0, 20.0)})
    best = dns.best_change(found)
    assert best is not None and best.name == "Cloudflare"
    assert found[0].address == "1.1.1.1" and found[1].system


def test_slow_only_for_new_names_is_worth_changing_too() -> None:
    """Seen on a real connection: 3 ms for what it knows, over 100 ms for anything new."""
    found = compare("10.0.0.1", {"10.0.0.1": (3.0, 172.0), "1.1.1.1": (9.8, 13.9)})
    best = dns.best_change(found)
    assert best is not None and best.address == "1.1.1.1"


def test_a_good_dns_stays() -> None:
    found = compare("10.0.0.1", {"10.0.0.1": (5.0, 30.0), "8.8.8.8": (4.0, 25.0)})
    assert dns.best_change(found) is None


def test_an_isp_that_shares_its_memory_is_asked_once() -> None:
    """The bug of a real connection: the ISP lists four servers with one memory. Asking all of them
    made three look instant, and the slow one was called good."""
    found = compare("10.0.0.1", {"10.0.0.1": (4.0, 192.0), "1.1.1.1": (9.4, 14.7)})
    assert [r.address for r in found if r.system] == ["10.0.0.1"]
    best = dns.best_change(found)
    assert best is not None and best.name == "Cloudflare"


def test_questions_without_an_answer_count() -> None:
    def result(name: str, lost: int, new: float, *, system: bool = False) -> ServerResult:
        return ServerResult(name, name, system, 9.0, new, lost, 42, False, lost, 12)

    mine = result("Do sistema", 5, 30.0, system=True)
    # The quickest answer of the three leaves half of the questions waiting: not a good change.
    best = dns.best_change([mine, result("Quad9", 6, 12.0), result("Google", 0, 20.0)])
    assert best is not None and best.name == "Google"
    # One lost packet is chance, and does not hand the place to a slower server.
    best = dns.best_change([mine, result("Cloudflare", 1, 12.0), result("Google", 0, 20.0)])
    assert best is not None and best.name == "Cloudflare"
    assert mine.works  # it knows the famous names: what fails is the rest


def test_a_silent_dns_is_replaced_quickly() -> None:
    found = compare("10.0.0.1", {"9.9.9.9": (12.0, 30.0)})
    mine = next(r for r in found if r.system)
    assert mine.cached_ms is None and mine.lost == mine.asked == len(DNS_NAMES)
    best = dns.best_change(found)
    assert best is not None and best.name == "Quad9"


def test_a_dns_that_invents_sites_is_told() -> None:
    found = compare("10.0.0.1", {"10.0.0.1": (5.0, 9.0)}, liars=("10.0.0.1",))
    assert [r.redirects for r in found if r.system] == [True]


def test_the_system_may_already_use_a_public_one() -> None:
    found = compare("1.1.1.1", {"1.1.1.1": (5.0, 9.0)})
    assert [(r.name, r.system) for r in found if r.address == "1.1.1.1"] == [("Cloudflare", True)]


# --- sites ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "place"),
    [
        ("globo.com", Place("https", "globo.com", 443)),
        (" https://site.com:8443/a?b=1 ", Place("https", "site.com", 8443, "/a?b=1")),
        ("192.168.0.1:80", Place("http", "192.168.0.1", 80)),
        ("http://site.com", Place("http", "site.com", 80)),
        ("ação.com.br", Place("https", "xn--ao-siap.com.br", 443)),
    ],
)
def test_addresses_as_people_type_them(text: str, place: Place) -> None:
    assert web.parse_address(text) == place


@pytest.mark.parametrize("text", ["", "dois nomes", "ftp://a.com", "site.com:99999", "roteador"])
def test_what_is_not_an_address_is_explained(text: str) -> None:
    with pytest.raises(ValueError):
        web.parse_address(text)


def visit(answer: bytes | None, *, scheme: str = "http", known: bool = True) -> web.WebResult:
    """One visit to a server that says ``answer`` (``None``: nobody at the port)."""

    async def work() -> web.WebResult:
        async def talk(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await reader.read(64)
            writer.write(answer or b"")
            writer.close()

        async def resolve(_: str) -> list[str]:
            return [HOME] if known else []

        async with await asyncio.start_server(talk, HOME, 0) as server:
            port = server.sockets[0].getsockname()[1]
            if answer is None:
                server.close()
                await server.wait_closed()
            return await web.check(Place(scheme, "site.com", port), resolve=resolve)

    return asyncio.run(work())


def test_a_site_that_works_has_every_step() -> None:
    found = visit(b"HTTP/1.1 301 Moved\r\n\r\n")
    assert found.failed_at is None and found.status == 301
    assert found.total_ms is not None and found.tls_ms is None


@pytest.mark.parametrize(
    ("options", "step"),
    [
        ({"answer": b"x", "known": False}, "dns"),
        ({"answer": None}, "connect"),
        ({"answer": b"not tls", "scheme": "https"}, "tls"),
        ({"answer": b"SSH-2.0-OpenSSH\r\n"}, "http"),
        ({"answer": b""}, "http"),
    ],
)
def test_the_step_that_failed_is_named(options: dict[str, Any], step: str) -> None:
    found = visit(**options)
    assert found.failed_at == step and found.error
    assert found.total_ms is None


# --- the command line -----------------------------------------------------------------------------


def test_the_calculator(capsys: pytest.CaptureFixture[str]) -> None:
    assert calc.megabytes_per_second(500) == 62.5
    assert calc.download_seconds(50, 0) is None
    seconds = calc.download_seconds(1, 100)
    assert seconds is not None and 80 < seconds < 90  # 80 s of data, plus the headers
    assert main(["tool", "calc", "500", "--file", "50"]) == 0
    assert "62,5 MB/s" in capsys.readouterr().out


def test_events_for_the_app(capsys: pytest.CaptureFixture[str]) -> None:
    async def work() -> int:
        async with await asyncio.start_server(lambda r, w: w.close(), HOME, 0) as server:
            port = server.sockets[0].getsockname()[1]
            return await asyncio.to_thread(main, ["tool", "port", HOME, str(port), "--json"])

    assert asyncio.run(work()) == 0
    event = json.loads(capsys.readouterr().out)
    assert event["event"] == "done" and event["open"] is True
    assert main(["tool", "site", "sem ponto"]) == 2
    assert "digite um endereço" in capsys.readouterr().err
