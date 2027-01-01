"""A run tells what it is doing, and whoever did not start it can follow (ispbench.runner.live)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from ispbench.runner import live
from ispbench.runner.lock import STARTED_BY, RunInProgressError, RunLock

ABOUT = {"scenario": "Casa", "campaign": "Semana", "legs": 1}


def names(heard: live.Heard) -> list[object]:
    return [event["event"] for event in heard.events]


def test_a_run_is_followed_from_the_start_to_the_end(tmp_path: Path) -> None:
    lock = RunLock(tmp_path / "run.lock")
    listener = live.Listener(lock.path)
    assert listener.poll() == live.Heard()
    with lock, live.Broadcast(lock, ABOUT) as told:
        first = listener.poll()
        assert names(first) == ["about"] and first.events[0]["campaign"] == "Semana"
        told.tell({"event": "run_started", "run_id": "a"})
        told.tell({"event": "latency", "rtt_ms": 10.0})
        told.tell({"event": "phase_started", "phase": "idle"})
        heard = listener.poll()
        assert names(heard) == ["run_started", "latency", "phase_started"] and not heard.over
        assert listener.poll().events == []
        told.tell({"event": "finished", "run_id": "a", "status": "ok"})
    last = listener.poll()
    assert names(last) == ["finished"] and last.over  # nothing is lost between the last two looks
    assert listener.poll() == live.Heard()


def test_who_arrives_late_hears_the_whole_story(tmp_path: Path) -> None:
    lock = RunLock(tmp_path / "run.lock")
    with lock, live.Broadcast(lock, ABOUT) as told:
        told.tell({"event": "run_started", "run_id": "a"})
        listener = live.Listener(lock.path)
        assert names(listener.poll()) == ["about", "run_started"]
        told.tell({"event": "phase_started", "phase": "idle"})
        # Again from the start, and only up to what was heard: the rest still comes by itself.
        assert [e["event"] for e in listener.again()] == ["about", "run_started"]
        assert names(listener.poll()) == ["phase_started"]


def test_a_long_story_comes_in_parts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "READ_BYTES", 600)
    lock = RunLock(tmp_path / "run.lock")
    with lock, live.Broadcast(lock, ABOUT) as told:
        for index in range(40):
            told.tell({"event": "phase_started", "phase": str(index)})
        listener = live.Listener(lock.path)
        phases: list[object] = []
        for _ in range(40):
            phases += [e["phase"] for e in listener.poll().events if "phase" in e]
        assert phases == [str(index) for index in range(40)]
        assert len(listener.again()) == 41


def test_half_a_line_waits_for_the_other_half(tmp_path: Path) -> None:
    lock = RunLock(tmp_path / "run.lock")
    with lock, live.Broadcast(lock, ABOUT):
        listener = live.Listener(lock.path)
        listener.poll()
        line = json.dumps({"event": "latency", "rtt_ms": 9.5})
        with live.live_path(lock.path).open("a", encoding="utf-8") as file:
            file.write(line[:12])
            file.flush()
            assert listener.poll().events == []
            file.write(line[12:] + "\n")
            file.flush()
            assert listener.poll().events == [{"event": "latency", "rtt_ms": 9.5}]


def test_one_run_after_the_other(tmp_path: Path) -> None:
    """The second begins before anybody looked: the first ended, and then there is another."""
    lock = RunLock(tmp_path / "run.lock")
    listener = live.Listener(lock.path)
    with lock, live.Broadcast(lock, {**ABOUT, "campaign": "Uma"}):
        listener.poll()
    with lock, live.Broadcast(lock, {**ABOUT, "campaign": "Outra"}):
        gone = listener.poll()
        assert gone.over and gone.events == []  # its story was already replaced
        assert listener.poll().events[0]["campaign"] == "Outra"


def test_the_runs_of_the_app_itself_are_not_of_somebody_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = RunLock(tmp_path / "run.lock")
    listener = live.Listener(lock.path, not_by="this app")
    monkeypatch.setenv(STARTED_BY, "this app")
    with lock, live.Broadcast(lock, ABOUT):
        assert listener.poll() == live.Heard()
    monkeypatch.setenv(STARTED_BY, "an app that closed")
    with lock, live.Broadcast(lock, ABOUT):
        assert names(listener.poll()) == ["about"]


def test_a_process_that_died_holds_nothing(tmp_path: Path) -> None:
    """Killed in the middle, it leaves its name behind, but the system gives the lock back."""
    path = tmp_path / "run.lock"
    code = (
        "import os, sys; from pathlib import Path\n"
        "from ispbench.runner.lock import RunLock; from ispbench.runner.live import Broadcast\n"
        "lock = RunLock(Path(sys.argv[1])); lock.acquire()\n"
        "Broadcast(lock, {}).__enter__().tell({'event': 'run_started'})\n"
        "print('ready', flush=True); sys.stdin.readline(); os._exit(9)\n"
    )
    process = subprocess.Popen(  # noqa: S603 - our own interpreter
        [sys.executable, "-c", code, str(path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    assert process.stdin is not None and process.stdout is not None
    assert process.stdout.readline().strip() == "ready"
    lock, listener = RunLock(path), live.Listener(path)
    assert lock.standing() is not None
    assert names(listener.poll()) == ["about", "run_started"]
    process.stdin.write("die\n")
    process.stdin.close()
    process.wait(timeout=30)
    process.stdout.close()
    assert lock.holder() != {} and lock.standing() is None
    assert listener.poll().over
    with lock:  # and the next one measures
        assert lock.standing() is not None


def test_asking_it_to_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "STOP_LOOK_S", 0.01)
    lock = RunLock(tmp_path / "run.lock")
    listener = live.Listener(lock.path)
    assert not listener.ask_to_stop()  # nobody to ask
    live.stop_path(lock.path).write_text("1 of another day", encoding="utf-8")
    asked = threading.Event()
    with lock, live.Broadcast(lock, ABOUT) as told:
        told.when_asked_to_stop(asked.set)
        assert not asked.wait(0.1)  # what was asked of another run is not of this one
        listener.poll()
        assert listener.ask_to_stop()
        assert asked.wait(10)
        assert not live.stop_path(lock.path).exists()


def test_a_disk_that_refuses_does_not_stop_the_run(tmp_path: Path) -> None:
    lock = RunLock(tmp_path / "run.lock")
    live.live_path(lock.path).mkdir()  # cannot be opened to write
    with lock, live.Broadcast(lock, ABOUT) as told:
        told.tell({"event": "run_started"})
        assert live.Listener(lock.path).poll() == live.Heard()


def test_nothing_is_left_when_everything_is_erased(tmp_path: Path) -> None:
    lock = RunLock(tmp_path / "run.lock")
    with lock, live.Broadcast(lock, ABOUT):
        pass
    assert live.live_path(lock.path).exists()
    live.forget(lock.path)
    live.forget(lock.path)
    assert [p.name for p in tmp_path.iterdir()] == ["run.lock"]


def test_the_message_says_since_when(tmp_path: Path) -> None:
    lock = RunLock(tmp_path / "run.lock")
    with lock, pytest.raises(RunInProgressError, match=rf"desde as \d\d:\d\d .*{os.getpid()}"):
        RunLock(lock.path).acquire()


def test_how_far_a_test_through_two_connections_is(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(live.time, "time", lambda: clock[0])
    pace = live.Pace(legs=2)
    pace.hear({"event": "connection_started", "index": 1, "of": 2, "at": 1000.0})
    pace.hear({"event": "run_started", "planned_s": 100, "at": 1000.0})
    clock[0] += 50
    assert (pace.left_s, pace.part) == (150.0, 0.25)
    clock[0] += 500
    assert pace.left_s == 100.0  # longer than planned: the other connection is still ahead
    pace.hear({"event": "waiting", "waited_s": 60})
    assert pace.phase == "waiting" and pace.left_s == 100.0
    # Heard only now, by who opened the app in the middle of the second one.
    pace.hear({"event": "connection_started", "index": 2, "of": 2, "at": clock[0] - 30})
    pace.hear({"event": "run_started", "planned_s": 100, "at": clock[0] - 30})
    assert pace.leg == 2 and pace.left_s == pytest.approx(70.0)
    clock[0] += 1000
    assert pace.left_s == 0.0 and pace.part == 0.98  # only the run says that it ended
