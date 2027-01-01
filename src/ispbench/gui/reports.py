"""The HTML report from the app: one file, charts inside, opens in any browser and prints to PDF.

For now the report is always in Portuguese: its main use is the one for the ISP and for Anatel.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from datetime import datetime
from functools import partial
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog, QWidget

from ispbench.domain import Scenario
from ispbench.gui import desktop, dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.plan.report import maps_of
from ispbench.i18n import language, tr, using
from ispbench.storage import Database


def _slug(text: str) -> str:
    return re.sub(r"[^\w-]+", "-", text.casefold()).strip("-")[:48] or "relatorio"


def _ask_path(parent: QWidget, scenario: Scenario) -> Path | None:
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    name = f"ispbench-{_slug(scenario.title)}-{datetime.now().astimezone():%Y-%m-%d}.html"
    chosen, _ = QFileDialog.getSaveFileName(
        parent,
        tr("Salvar relatório"),
        str(Path(folder or Path.home()) / name),
        tr("Página da web (*.html)"),
    )
    if not chosen:
        return None
    path = Path(chosen)
    return path if path.suffix.lower() == ".html" else path.with_suffix(".html")


def _write(parent: QWidget, ctx: AppContext, path: Path, make: Callable[[Database], str]) -> None:
    def done(_: object) -> None:
        if not desktop.open_path(path):
            ctx.say(tr("Guardado em {path}").format(path=path))

    def failed(why: str) -> None:
        dialogs.inform(parent, tr("Não deu para salvar o relatório"), why, error=True)

    spoken = language()

    def work(db: Database) -> None:
        with using(spoken):  # even if the person changes the one of the app meanwhile
            path.write_text(make(db), encoding="utf-8")

    ctx.say(tr("Fazendo o relatório…"))
    ctx.chores.add(work, done, failed)


def save_complaint(
    parent: QWidget, ctx: AppContext, scenario: Scenario, letter: str, weak: Sequence[str],
    contacts: Sequence[tuple[str, str, str, str, str]],
) -> None:  # fmt: skip
    """The report with the complaint, and each contact, before the numbers that prove it."""
    path = _ask_path(parent, scenario)
    if path is None:
        return
    from ispbench.reports.html import ComplaintView, build

    view = ComplaintView(letter, tuple(weak), list(contacts))
    title = tr("Reclamação sobre a internet")
    _write(parent, ctx, path, lambda db: build(db, [scenario], title=title, complaint=view))


def save_report(parent: QWidget, ctx: AppContext, scenarios: Sequence[Scenario]) -> None:
    if not scenarios:
        dialogs.inform(
            parent,
            tr("Ainda não há o que relatar"),
            tr("Crie um cenário e faça uma medição; depois o relatório sai daqui."),
        )
        return
    path = _ask_path(parent, scenarios[0])
    if path is None:
        return
    from ispbench.reports.html import build  # Jinja2 costs a quarter of the time to open the app

    _write(parent, ctx, path, lambda db: build(
        db, scenarios, maps=partial(maps_of, db, on_window=ctx.chores.on_window)
    ))  # fmt: skip
