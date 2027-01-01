"""Measuring from the app: the app never measures itself (docs/adr/0003). It starts
``ispbench run --progress json --control`` and reads one event per line.

The child is a plain process, not tied to the window: closing the app leaves a run going, and it
is saved like any other. ``cancel`` asks it to stop; what was measured until then is kept.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from ispbench.domain import Profile
from ispbench.i18n import tr
from ispbench.launch import cli_command
from ispbench.runner.lock import STARTED_BY

THIS_APP = uuid.uuid4().hex
"""Goes with the runs started from here, to tell them from the ones of a campaign, of the command
line or of an app that closed (``ispbench.gui.going``)."""
BUSY = 3
"""How the command line ends when another run holds the turn."""


def run_arguments(
    *,
    scenario_id: str,
    profile: Profile,
    db_path: Path,
    via: str = "auto",
    room: str | None = None,
    spot: tuple[float, float] | None = None,
    floor: str | None = None,
    simulate: bool = False,
    sim_preset: str | None = None,
    sim_scale: str | None = None,
) -> list[str]:
    args = [
        "run",
        "--progress",
        "json",
        "--control",
        "--profile",
        str(profile),
        "--scenario",
        scenario_id,
        "--db",
        str(db_path),
    ]
    if via != "auto":
        args += ["--via", via]
    if room is not None:
        args.append(f"--room={room}")  # in one piece: a name may start with a dash
    if spot is not None:
        args.append(f"--spot={spot[0]:.3f},{spot[1]:.3f}")
        if floor is not None:
            args.append(f"--floor={floor}")
    if simulate:
        args.append("--simulate")
        if sim_preset:
            args += ["--sim-preset", sim_preset]
        if sim_scale:
            args += ["--time-scale", sim_scale]
    return args


def failure_text(code: int, errors: str) -> str:
    """Why a run did not even start."""
    if code == BUSY:
        return tr(
            "Outra medição já está em andamento neste computador (talvez uma agendada). "
            "Espere ela terminar e tente de novo."
        )
    detail = errors.splitlines()[-1] if errors else tr("código {code}").format(code=code)
    return tr("A medição não começou: {detail}").format(detail=detail)


class MeasureProcess(QObject):
    progress = Signal(dict)
    """One progress event of the run (docs/plano/05-arquitetura.md, 5.2)."""
    ended = Signal(int, str)
    """Exit code and the last lines of the error output."""

    def __init__(self) -> None:
        super().__init__()
        self._process: subprocess.Popen[str] | None = None
        self.run_id: str | None = None
        self.status: str | None = None

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self, arguments: list[str]) -> None:
        if self.running:
            raise RuntimeError("a run is already going")
        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            # No console window flashing up, and a run that outlives the app.
            kwargs["creationflags"] = (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        else:
            kwargs["start_new_session"] = True
        environment = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
                           **{STARTED_BY: THIS_APP})  # fmt: skip
        self.run_id = None
        self.status = None
        self._process = subprocess.Popen(  # noqa: S603 - our own executable, fixed arguments
            [*cli_command(), *arguments],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=environment,
            **kwargs,
        )
        threading.Thread(target=self._read, name="ispbench-run-reader", daemon=True).start()

    def _read(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        errors: list[str] = []

        def drain() -> None:
            if process.stderr is not None:
                errors.extend(process.stderr.readlines()[-20:])

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        for line in process.stdout:
            text = line.strip()
            if not text.startswith("{"):
                continue
            try:
                event = json.loads(text)
            except ValueError:
                continue
            if event.get("event") == "run_started":
                self.run_id = event.get("run_id")
            elif event.get("event") == "finished":
                self.status = event.get("status")
            self.progress.emit(event)
        code = process.wait()
        reader.join(timeout=2)
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()
        self.ended.emit(code, "".join(errors).strip())

    def cancel(self) -> None:
        process = self._process
        if process is None or process.poll() is not None or process.stdin is None:
            return
        try:
            process.stdin.write("cancel\n")
            process.stdin.flush()
        except OSError:
            process.terminate()

    def stop(self) -> None:
        """End it now: for what has nothing worth keeping, like a tool."""
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()

    def detach(self) -> None:
        """Let the run go on without the app: close our end of the pipes and forget it."""
        process = self._process
        if process is None:
            return
        for stream in (process.stdin,):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
        self._process = None
