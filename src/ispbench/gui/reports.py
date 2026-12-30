"""The HTML report from the app: one file, charts inside, opens in any browser and prints to PDF.

For now the report is always in Portuguese: its main use is the one for the ISP and for Anatel.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from functools import partial
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog, QWidget

from ispbench.domain import Scenario
from ispbench.gui import desktop, dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.plan.report import maps_of
from ispbench.i18n import tr, using


def _slug(text: str) -> str:
    return re.sub(r"[^\w-]+", "-", text.casefold()).strip("-")[:48] or "relatorio"


def save_report(parent: QWidget, ctx: AppContext, scenarios: Sequence[Scenario]) -> Path | None:
    if not scenarios:
        dialogs.inform(
            parent,
            tr("Ainda não há o que relatar"),
            tr("Crie um cenário e faça uma medição; depois o relatório sai daqui."),
        )
        return None
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    name = f"ispbench-{_slug(scenarios[0].title)}-{datetime.now().astimezone():%Y-%m-%d}.html"
    chosen, _ = QFileDialog.getSaveFileName(
        parent,
        tr("Salvar relatório"),
        str(Path(folder or Path.home()) / name),
        tr("Página da web (*.html)"),
    )
    if not chosen:
        return None
    path = Path(chosen)
    if path.suffix.lower() != ".html":
        path = path.with_suffix(".html")
    from ispbench.reports.html import build  # Jinja2 costs a quarter of the time to open the app

    try:
        with using("pt_BR"):
            html = build(ctx.db, scenarios, maps=partial(maps_of, ctx.db))
        path.write_text(html, encoding="utf-8")
    except OSError as exc:
        dialogs.inform(parent, tr("Não deu para salvar o relatório"), str(exc), error=True)
        return None
    if not desktop.open_path(path):
        ctx.say(tr("Guardado em {path}").format(path=path))
    return path
