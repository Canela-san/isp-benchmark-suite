"""The notices on the phone, the look for a newer version, and what is suggested to leave out."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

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
    monkeypatch.setattr(doctor, "install_kind", lambda: "deb")
    assert not updates.is_due(asked, NOW)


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
