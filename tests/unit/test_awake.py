from __future__ import annotations

import subprocess
import sys

import pytest

from ispbench.runner import awake as module


@pytest.mark.skipif(sys.platform == "win32", reason="asks systemd")
def test_the_hold_lasts_as_long_as_the_measurement(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[subprocess.Popen[bytes]] = []
    real = subprocess.Popen

    def popen(argv: list[str], **options: object) -> subprocess.Popen[bytes]:
        assert argv[0] == "systemd-inhibit" and "--what=sleep:idle" in argv
        started.append(real([argv[-1]], **options))  # type: ignore[call-overload]
        return started[-1]

    monkeypatch.setattr(module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(module.subprocess, "Popen", popen)
    with pytest.raises(RuntimeError, match="no meio"), module.awake():
        assert started[0].poll() is None
        raise RuntimeError("no meio")
    assert started[0].poll() == 0


@pytest.mark.skipif(sys.platform == "win32", reason="asks systemd")
def test_a_system_without_it_measures_all_the_same(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module.shutil, "which", lambda _: None)
    with module.awake():
        pass
