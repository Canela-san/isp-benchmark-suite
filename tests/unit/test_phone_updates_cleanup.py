"""The notices on the phone, the look for a newer version, and what is suggested to leave out."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from ispbench import config as config_module
from ispbench import doctor, phone, updates
from ispbench.analysis.cleanup import CANCELLED, REASONS, suspects
from ispbench.campaigns import notify
from ispbench.config import NTFY, Config
from ispbench.domain import RunStatus
from ispbench.domain.flags import BACKGROUND_TRAFFIC, CPU_BUSY, DESCRIPTIONS, VPN
from tests.factories import make_run

ON = Config(phone=True, phone_topic="ispbench-abcd-efgh-jkmn")
NOW = datetime(2026, 12, 31, 12, tzinfo=UTC)

# --- the phone ------------------------------------------------------------------------------------


def server(*answers: int) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        code = answers[min(len(asked), len(answers)) - 1]
        if code == 0:
            raise httpx.ConnectError("no internet yet")
        return httpx.Response(code)

    return httpx.MockTransport(answer), asked


def test_what_goes_to_the_phone() -> None:
    transport, asked = server(200)
    assert phone.send(ON, "A internet voltou", "Ficou 7 min fora.", transport=transport)
    [request] = asked
    assert str(request.url) == "https://ntfy.sh/" and request.method == "POST"
    assert json.loads(request.content) == {
        "topic": ON.phone_topic, "title": "A internet voltou", "message": "Ficou 7 min fora."
    }  # fmt: skip
    assert "topic" not in str(request.url) and request.headers["user-agent"] == "ispbench"


@pytest.mark.parametrize(("answers", "arrives", "tries"), [
    ((0, 0, 200), True, 3), ((503, 200), True, 2), ((0,), False, 3), ((403,), False, 1),
])  # fmt: skip
def test_it_insists_only_when_it_may_help(
    answers: tuple[int, ...], arrives: bool, tries: int
) -> None:
    transport, asked = server(*answers)
    assert phone.send(ON, "a", "b", transport=transport, sleep=lambda _: None) is arrives
    assert len(asked) == tries


def test_nothing_goes_unless_asked() -> None:
    transport, asked = server(200)
    for config in (Config(), ON.with_(phone=False), ON.with_(phone_topic="não vale/isto"),
                   ON.with_(phone_server="http://exemplo.com")):  # fmt: skip
        assert not phone.send(config, "a", "b", transport=transport)
    assert not asked


def test_a_long_notice_is_cut_and_a_topic_is_hard_to_guess() -> None:
    transport, asked = server(200)
    assert phone.send(ON, "a", "é" * 5000, transport=transport)
    assert len(asked[0].content) < 4096 * 2 and "…" in json.loads(asked[0].content)["message"]
    drawn = {phone.new_topic() for _ in range(200)}
    assert len(drawn) == 200 and all(phone.TOPIC.fullmatch(t) and len(t) == 23 for t in drawn)


@pytest.mark.parametrize(("address", "problem"), [
    (NTFY, False), ("https://avisos.exemplo.com:8443", False), ("http://192.168.0.9:80", False),
    ("http://caixa.local", False), ("http://exemplo.com", True), ("ftp://192.168.0.9", True),
    ("https://a:b@exemplo.com", True), ("ntfy.sh", True), ("", True),
])  # fmt: skip
def test_where_the_notices_may_go(address: str, problem: bool) -> None:
    assert phone.server_problem(address) is problem


def test_told_here_and_there(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    monkeypatch.delenv("ISPBENCH_NO_NOTIFICATIONS", raising=False)
    monkeypatch.setattr(notify, "notify", lambda title, _: not sent.append(f"pc {title}"))
    monkeypatch.setattr(phone, "send", lambda _, title, __: not sent.append(f"phone {title}"))
    assert notify.tell("a", "b") and sent == ["pc a"]
    config_module.save(ON)
    assert notify.tell("c", "d") and sent[1:] == ["pc c", "phone c"]


# --- a newer version ------------------------------------------------------------------------------


def github(tag: object, status: int = 200) -> httpx.MockTransport:
    return httpx.MockTransport(lambda _: httpx.Response(status, json={"tag_name": tag}))


def test_a_newer_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "__version__", "0.9.0")
    monkeypatch.setattr(doctor, "install_kind", lambda: "setup")
    asked = Config(updates="yes")
    assert updates.is_due(asked, NOW) and not updates.is_due(Config(), NOW)
    found = updates.look(asked, NOW, github("v0.10.0"))
    assert updates.newer(found) == "0.10.0"  # and not 0.9.0, that comes later in a dictionary
    assert not updates.is_due(found, NOW + timedelta(hours=20))
    assert updates.is_due(found, NOW + timedelta(hours=25))
    assert updates.newer(found.with_(updates_off="0.10.0")) == ""
    assert updates.newer(found.with_(updates="no")) == ""
    for tag in ("v0.9.0", "v0.8.9"):
        assert updates.newer(updates.look(asked, NOW, github(tag))) == ""
    for odd in (github(None), github(["v9.9.9"]), github("v9", 200), github("v9.9.9", 403),
                httpx.MockTransport(lambda _: httpx.Response(200, text="<html>"))):  # fmt: skip
        again = updates.look(asked, NOW, odd)
        assert updates.newer(again) == "" and again.updates_at  # it asks again tomorrow
    monkeypatch.setattr(doctor, "install_kind", lambda: "msix")
    assert not updates.is_due(asked, NOW)  # the Store looks after its own


POLICY = """ispbench:
  Installed: 0.9.0
  Candidate: {version}
  Version table:
     1.2.0 500
"""


@pytest.fixture
def apt(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """An installation by apt, whose lists already have some version."""
    monkeypatch.setattr(updates, "__version__", "0.9.0")
    monkeypatch.setattr(doctor, "install_kind", lambda: "deb")
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")

    def has(version: str) -> None:
        def run(argv: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
            assert options["env"]["LC_ALL"] == "C"  # the words are in English for us
            return subprocess.CompletedProcess(argv, 0, stdout=POLICY.format(version=version))

        monkeypatch.setattr(subprocess, "run", run)

    return has


def test_what_apt_knows_needs_no_question(
    apt: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody is asked anything on the internet: it is already in the computer."""
    monkeypatch.setattr(updates, "ask_github", lambda *_: pytest.fail("asked without a yes"))
    apt("0.9.0")
    assert updates.newer(updates.look_around(Config(), NOW)) == ""
    apt("1.0.0")
    found = updates.look_around(Config(), NOW)
    assert updates.newer(found) == "1.0.0"
    assert updates.newer(found.with_(updates_off="1.0.0")) == ""
    assert updates.look_around(Config(updates="no"), NOW) == Config(updates="no")
    apt("(none)")
    assert updates.from_apt() == ""


def test_the_newest_of_what_the_two_say(
    apt: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    apt("1.0.0")
    monkeypatch.setattr(updates, "ask_github", lambda *_: "1.1.0")
    assert updates.newer(updates.look_around(Config(updates="yes"), NOW)) == "1.1.0"
    apt("1.2.0")
    assert updates.newer(updates.look_around(Config(updates="yes"), NOW)) == "1.2.0"


def test_without_an_answer_from_apt(
    apt: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(*_: object, **__: object) -> None:
        raise subprocess.TimeoutExpired("apt-cache", 15)

    monkeypatch.setattr(subprocess, "run", slow)
    assert updates.from_apt() == ""
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert updates.from_apt() == ""


def test_an_update_under_an_open_window(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    program = tmp_path / "ispbench-gui"
    program.write_bytes(b"old")
    assert not updates.replaced()  # from the source there is nothing to replace
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(program))
    monkeypatch.setattr(updates, "_OPENED_WITH", updates._mark())
    assert not updates.replaced()
    new = tmp_path / "new"
    new.write_bytes(b"new and bigger")
    new.replace(program)  # what dpkg does
    assert updates.replaced()
    program.unlink()
    assert not updates.replaced()  # in the middle of it: wait for the new one


# --- what to leave out ----------------------------------------------------------------------------


def test_what_is_suggested_and_why() -> None:
    runs = [
        make_run(flags=()),
        vpn := make_run(flags=(BACKGROUND_TRAFFIC, VPN)),
        busy := make_run(flags=(CPU_BUSY,)),
        stopped := make_run(status=RunStatus.CANCELLED),
        make_run(flags=(VPN,), ignored=True),
        make_run(flags=(VPN,), starred=True),
    ]
    found = suspects(runs)
    assert [(s.reason, s.run_ids) for s in found] == [
        (CANCELLED, (stopped.id,)), (VPN, (vpn.id,)), (CPU_BUSY, (busy.id,))
    ]  # fmt: skip
    assert suspects(runs, since=vpn.started_at) == []
    assert {key for key, *_ in REASONS} - {CANCELLED} <= set(DESCRIPTIONS)
