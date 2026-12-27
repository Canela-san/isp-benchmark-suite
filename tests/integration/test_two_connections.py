"""With the cable and the Wi-Fi on, the traffic of a run really goes by the chosen one."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

INSIDE = ["unshare", "-Urn"]


def _allowed() -> bool:
    """Not every system lets an ordinary user have a network of its own."""
    if sys.platform != "linux" or not all(shutil.which(x) for x in ("unshare", "nsenter", "ip")):
        return False
    test = [*INSIDE, "ip", "link", "add", "a0", "type", "veth", "peer", "name", "a1"]
    return subprocess.run(test, capture_output=True, check=False).returncode == 0


@pytest.mark.skipif(not _allowed(), reason="needs unprivileged network namespaces")
def test_each_connection_carries_its_own_traffic() -> None:
    script = Path(__file__).with_name("two_cards.py")
    done = subprocess.run(
        [*INSIDE, sys.executable, str(script)], capture_output=True, text=True, timeout=25,
        check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["routes"] == ["cable0", "radio0"]
    assert found["can"] == [True, True]
    for name, card in (("cable0", "cable0"), ("radio0", "radio0"), ("system", "cable0")):
        for kind, (answered, used) in found["said"][name].items():
            assert answered, (name, kind)
            assert used == [card], (name, kind)
