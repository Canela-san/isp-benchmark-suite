"""What every screen shares: the database, the person's choices, the theme, and the signals that
tell the screens to refresh."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer, Signal

from ispbench import config as config_module
from ispbench import detect, example, paths
from ispbench.analysis.compare import lowered
from ispbench.campaigns import service
from ispbench.campaigns.schedule import MemoryScheduler, Scheduler, SchedulerError, system_scheduler
from ispbench.detect import Provider
from ispbench.domain import Computer, Scenario
from ispbench.domain.clock import utc_now
from ispbench.gui import threads
from ispbench.gui.chores import Chores
from ispbench.gui.connected import Connected
from ispbench.gui.going import Going
from ispbench.gui.theme import Tokens
from ispbench.gui.toast import Said
from ispbench.i18n import tr
from ispbench.meanwhile import Meanwhile, meanwhile
from ispbench.measured import tidy, untidy
from ispbench.netinfo import Adapter, NetContext
from ispbench.services import empty_old_trash
from ispbench.storage import Database, copies
from ispbench.storage.salvage import open_mark
from ispbench.watch.autostart import Autostart, MemoryAutostart, system_autostart

if TYPE_CHECKING:
    from ispbench.gui.plan.draft import Draft
    from ispbench.simnet import SimNetwork

WATCH_MS = 5000
TIDY_MS = 2500
MOST_UNDO = 30


class AppContext(QObject):
    closing = Signal()
    """The database is about to go: nothing may ask for it any more."""
    data_changed = Signal()
    """Runs or scenarios were added, changed or removed."""
    active_changed = Signal()
    """Another scenario became the active one."""
    config_changed = Signal()
    """The person chose something else, here or in the terminal."""
    said = Signal(object)
    """A ``toast.Said``: a short notice for the window to show."""

    def __init__(
        self, tokens: Tokens, settings: config_module.Config, db_path: Path, *,
        example: bool = False,
    ) -> None:  # fmt: skip
        """``example``: with made-up data. Nothing of the person's changes: neither the choices,
        nor the campaigns, nor the watch, and a test measures a simulated network."""
        super().__init__()
        self.example = example
        self.tokens = tokens
        self.config = settings
        self._config_at = self._config_time()
        self.db_path = db_path
        self.damaged = False
        """The file gave an error that only a damaged one gives: the next time the app opens, it
        looks at the whole of it first."""
        self.db = Database.open(db_path)
        with contextlib.suppress(OSError):
            open_mark(db_path).touch()
        # A demo or a test measures a simulated network instead of the real one.
        self.simulate = example or os.environ.get("ISPBENCH_SIMULATE", "") not in ("", "0")
        self.sim_preset = os.environ.get("ISPBENCH_SIM_PRESET") or None
        self.sim_scale = os.environ.get("ISPBENCH_SIM_SCALE") or None
        self.connected = Connected(self._read_connections, self._ask_provider)
        self.scheduler: Callable[[], Scheduler] = system_scheduler
        """The system's scheduler, for the campaigns; raises ``SchedulerError`` without one."""
        self.autostart: Callable[[], Autostart] = system_autostart
        """What keeps the outage watch running; raises ``SchedulerError`` without a way."""
        if self.simulate:
            demo, demo_watch = MemoryScheduler(), MemoryAutostart()
            self.scheduler = lambda: demo
            self.autostart = lambda: demo_watch
        self._undo: list[tuple[str, Callable[[], object]]] = []
        self.plan_drafts: dict[str, Draft] = {}
        """What was done to each plan since the app opened: leaving the screen loses nothing."""
        self.measuring: Callable[[], bool] = lambda: False
        """Whether this window is measuring; the main window says."""
        self.going = Going(db_path.with_name("run.lock"), self)
        """What somebody else is measuring, like a campaign."""
        self.going.ended.connect(lambda _: self.data_changed.emit())
        with contextlib.suppress(sqlite3.OperationalError):
            empty_old_trash(self.db)  # a run being saved right now is no reason not to open
        self.chores = Chores(db_path, self)
        """Files that take a while, made while the window stays free."""
        self._rooms: dict[str, str | None] = {}
        self.away_since = "" if example else settings.seen_at
        """When the person was last here, while what happened since is still to be told."""
        self._meanwhile: dict[str, Meanwhile | None] = {}
        self._tidying: threading.Thread | None = None
        self._closing = threading.Event()
        if not example:
            QTimer.singleShot(TIDY_MS, self, self._tidy)  # the first screen comes first
        self._seen = self._data_version()
        self._watch = QTimer(self)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self._look_outside)
        self._watch.start()
        self.data_changed.connect(self._noted)

    # --- while nobody was looking ---------------------------------------------------------------

    def meanwhile(self, scenario: Scenario) -> Meanwhile | None:
        """What happened in this scenario since the person was last here. It is worked out once:
        what is measured from now on is not about the time away."""
        if not self.away_since:
            return None
        if scenario.id not in self._meanwhile:
            self._meanwhile[scenario.id] = meanwhile(self.db, scenario, self.away_since)
        return self._meanwhile[scenario.id]

    def came_back(self, left_at: str) -> None:
        self.away_since = left_at
        self._meanwhile.clear()

    def was_here(self, at: str = "") -> None:
        """The person saw the app until ``at``, or until now."""
        if not self.example:
            self.save_config(self.config.with_(seen_at=at or utc_now()))

    # --- saying and taking back -----------------------------------------------------------------

    def say(self, text: str, action: str = "", run: Callable[[], object] | None = None) -> None:
        """A short notice that leaves by itself, instead of a window to close."""
        self.said.emit(Said(text, action, run))

    def did(self, text: str, undo: Callable[[], object]) -> None:
        """Something that can be taken back, by the notice or with Ctrl+Z."""
        self._undo.append((text, undo))
        del self._undo[:-MOST_UNDO]
        self.say(text, "", self.undo)

    def undo(self) -> bool:
        if not self._undo:
            return False
        text, undo = self._undo.pop()
        undo()
        self.say(tr("Desfeito: {what}").format(what=lowered(text.rstrip("."))))
        return True

    @classmethod
    def create(cls, tokens: Tokens) -> AppContext:
        return cls(tokens, config_module.load(), paths.database_path())

    @classmethod
    def of_example(cls, tokens: Tokens, mine: config_module.Config) -> AppContext:
        """Made again each time, in a folder of its own: whatever was changed there is gone."""
        path = paths.data_dir() / "exemplo" / "exemplo.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob("exemplo.db*"):
            old.unlink()
        example.create(path)
        settings = config_module.Config(
            onboarded=True, language=mine.language, theme=mine.theme,
            history_columns=mine.history_columns,
        )  # fmt: skip
        return cls(tokens, settings, path, example=True)

    # --- changes made by others -----------------------------------------------------------------

    def _data_version(self) -> int:
        """Changes when another connection writes: the command line, a run left going without the
        window. Our own writes do not count."""
        return int(self.db.conn.execute("PRAGMA data_version").fetchone()[0])

    def _noted(self) -> None:
        self._seen = self._data_version()

    def _tidy(self) -> None:
        """Out of the way of the screens, with a connection of its own: the weekly copy and, after
        an update, putting in order what versions before kept in a slower way."""

        def work() -> None:
            with (
                contextlib.suppress(sqlite3.Error, OSError),
                Database.open(self.db_path) as db,
            ):
                copies.weekly(db, self.config.copies_to)
                while untidy(db) and tidy(db, budget_s=0.2) and not self._closing.wait(0.05):
                    pass

        if self._closing.is_set():
            return
        self._tidying = threads.start(work, "tidy")

    def _look_outside(self) -> None:
        if self._tidying is not None:
            if self._tidying.is_alive():
                return  # nothing the screens show is changing
            self._tidying = None
        if self.measuring():
            return  # our own run writes at the end, and the window refreshes then
        chosen_at = self._config_time()
        config_changed = chosen_at is not None and chosen_at != self._config_at and not self.example
        if config_changed:
            self.config, self._config_at = config_module.load(), chosen_at
            self.config_changed.emit()
        if config_changed or self._data_version() != self._seen:
            self.data_changed.emit()

    def go_back_to(self, copy: Path, undo: Path | None = None) -> None:
        """Another database in the place of this one: the campaigns of the system follow it.
        ``undo``: the copy of what there is now, when it was already made."""
        copies.restore(self.db, copy, self.db.copies_folder, undo)
        with contextlib.suppress(SchedulerError):
            service.sync(self.db, self.scheduler(), db_path=self.db_path)
        self.data_changed.emit()

    def save_config(self, settings: config_module.Config) -> None:
        self.config = settings
        if self.example:  # only the look of the app goes along, back to the person's data
            config_module.save(
                config_module.load().with_(language=settings.language, theme=settings.theme)
            )
            return
        config_module.save(settings)
        self._config_at = self._config_time()
        self.config_changed.emit()

    @staticmethod
    def _config_time() -> int | None:
        """When the choices were last written, by this window or by the command line."""
        try:
            return config_module.config_path().stat().st_mtime_ns
        except OSError:
            return None

    @property
    def may_ask_isp(self) -> bool:
        """The ISP is told by the server of the speed test, only when the person uses it."""
        return self.config.provider == "cloudflare" and not self.simulate

    def _read_connections(self) -> list[NetContext]:
        from ispbench import netinfo

        if self.simulate:
            network = self._simulated()
            return netinfo.collect_all(network.links, network.context)
        return netinfo.collect_all()

    def _ask_provider(self, context: NetContext | None, ask_internet: bool) -> Provider:
        if self.simulate:
            return Provider("Operadora Simulada", "Simulada AX3000")
        return detect.find_provider(context, ask_internet=ask_internet)

    def _simulated(self) -> SimNetwork:
        from ispbench.simnet import PRESETS, SimNetwork

        make = PRESETS.get(self.sim_preset or "")
        return SimNetwork(make() if make else None)

    # --- this computer --------------------------------------------------------------------------

    def this_computer(self) -> tuple[Computer, Adapter | None]:
        """This computer, by the name the person gave it, and the network card in use."""
        if self.simulate:
            network = self._simulated()
            found, card = network.computer()[0], network.context().adapter
        else:
            from ispbench import netinfo
            from ispbench.netinfo.hardware import read_computer

            found, card = read_computer()[0], netinfo.collect().adapter
        known = self.db.computers.get(found.id)
        return (replace(found, name=known.name) if known else found), card

    # --- the active scenario --------------------------------------------------------------------

    def active_scenario(self) -> Scenario | None:
        """The scenario of the manual measurements: the chosen one, or else the first."""
        chosen = self.config.active_scenario
        if chosen:
            scenario = self.db.scenarios.get(chosen)
            if scenario is not None and not scenario.archived:
                return scenario
        scenarios = self.db.scenarios.list()
        return scenarios[0] if scenarios else None

    def room_of(self, scenario: Scenario) -> str | None:
        """Where the next measurement of a scenario is made: what the person last said, or else
        the room of the last one."""
        if scenario.id in self._rooms:
            return self._rooms[scenario.id]
        return self.db.runs.last_room(scenario.id)

    def go_to_room(self, scenario: Scenario, room: str | None) -> None:
        self._rooms[scenario.id] = room

    def set_active(self, scenario_id: str | None) -> None:
        if scenario_id == self.config.active_scenario:
            return
        self.save_config(self.config.with_(active_scenario=scenario_id))
        self.active_changed.emit()

    def unschedule(self, scenario_id: str | None = None) -> None:
        """Before deleting a scenario (or everything): its campaigns leave the system too. Left
        behind, a timer would only find nothing to do and remove itself."""
        if self.db.campaigns.list(scenario_id=scenario_id):
            with contextlib.suppress(SchedulerError):
                service.unschedule_all(self.db, self.scheduler(), scenario_id)
        others = [s for s in self.db.scenarios.list() if s.id != scenario_id]
        if (scenario_id is None or not others) and not self.example:  # nothing left to watch
            with contextlib.suppress(SchedulerError):
                self.autostart().remove()
            paths.watch_state_path().unlink(missing_ok=True)

    def close(self) -> None:
        self.closing.emit()
        self._watch.stop()
        self.going.close()
        self.connected.close()
        self._closing.set()
        if self._tidying is not None:
            self._tidying.join(timeout=5)
        self.chores.close()
        self.db.close()
        if not self.damaged:
            with contextlib.suppress(OSError):
                open_mark(self.db_path).unlink(missing_ok=True)
        if self.example:
            with contextlib.suppress(OSError):
                for left in self.db_path.parent.glob(f"{self.db_path.name}*"):
                    left.unlink()
                self.db_path.parent.rmdir()
