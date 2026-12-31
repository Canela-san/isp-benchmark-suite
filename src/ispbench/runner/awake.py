"""The computer does not fall asleep halfway through a measurement.

It holds only while measuring, and only the sleep the system decides by itself: closing the lid
still works. Best effort: where the system says no, the measurement goes on as always.
"""

from __future__ import annotations

import contextlib
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager

from ispbench.i18n import tr
from ispbench.paths import system_environment

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def inhibit_command(why: str) -> list[str]:
    """systemd holds the sleep while the program it starts lives; ``cat`` lives until its input
    closes, which happens even when this process is killed."""
    return [
        "systemd-inhibit", "--what=sleep:idle", "--who=ISP Bench", f"--why={why}", "--mode=block",
        "cat",
    ]  # fmt: skip


@contextmanager
def _held_by_systemd(why: str) -> Iterator[None]:
    holder: subprocess.Popen[bytes] | None = None
    if shutil.which("systemd-inhibit"):
        with contextlib.suppress(OSError):
            holder = subprocess.Popen(  # noqa: S603 - fixed program
                inhibit_command(why),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=system_environment(),
            )
    try:
        yield
    finally:
        if holder is not None:
            if holder.stdin is not None:
                with contextlib.suppress(OSError):
                    holder.stdin.close()
            try:
                holder.wait(timeout=3)
            except subprocess.TimeoutExpired:
                holder.kill()


@contextmanager
def awake(why: str = "") -> Iterator[None]:
    why = why or tr("Medição da internet em andamento")
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        try:
            yield
        finally:
            kernel.SetThreadExecutionState(ES_CONTINUOUS)
    else:
        with _held_by_systemd(why):
            yield
