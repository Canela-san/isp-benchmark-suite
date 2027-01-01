"""Taking an analysis out of the app: files, the clipboard and the report put together from several
panels."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtWidgets import QFileDialog, QWidget

from ispbench.explore import export
from ispbench.explore.answer import Answer
from ispbench.explore.maker import ChartAnswer
from ispbench.gui import desktop, dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.plots import paper
from ispbench.gui.theme import LIGHT, Tokens
from ispbench.i18n import tr

BOM = "\ufeff"
"""So a spreadsheet knows the accents are UTF-8."""


def slug(text: str) -> str:
    return re.sub(r"[^\w-]+", "-", text.casefold()).strip("-")[:48] or "analise"


def ask_path(
    parent: QWidget, title: str, name: str, kinds: Sequence[tuple[str, str]]
) -> Path | None:
    """Where to save. ``kinds`` are ``(name, suffix)``: the one chosen, or typed, is respected."""
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    start = Path(folder or Path.home()) / f"{name}-{datetime.now().astimezone():%Y-%m-%d}"
    filters = [f"{text} (*{suffix})" for text, suffix in kinds]
    chosen, used = QFileDialog.getSaveFileName(
        parent, title, f"{start}{kinds[0][1]}", ";;".join(filters)
    )
    if not chosen:
        return None
    path = Path(chosen)
    if path.suffix.lower() not in {suffix for _, suffix in kinds}:
        suffix = kinds[filters.index(used)][1] if used in filters else kinds[0][1]
        path = path.with_name(path.name + suffix)
    return path


def write(ctx: AppContext, parent: QWidget, path: Path, save: Callable[[Path], object], *,
          show: bool = False) -> bool:  # fmt: skip
    try:
        save(path)
    except OSError as exc:
        dialogs.inform(parent, tr("Não deu para guardar"), str(exc), error=True)
        return False
    _written(ctx, path, show=show)
    return True


def _written(ctx: AppContext, path: Path, *, show: bool) -> None:
    if show and desktop.open_path(path):
        ctx.say(tr("Guardado em {path}").format(path=path))
    else:
        ctx.say(tr("Guardado em {path}").format(path=path), tr("Abrir"),
                lambda: desktop.open_path(path))  # fmt: skip


def _text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="")


def write_picture(ctx: AppContext, parent: QWidget, path: Path, image: QImage, *,
                  show: bool = False) -> None:  # fmt: skip
    """Squeezing a big picture takes a second, which the window does not have to wait for."""

    def work(_: object) -> None:
        if not image.save(str(path)):
            raise OSError(tr("Não deu para escrever em {path}").format(path=path))

    def failed(why: str) -> None:
        dialogs.inform(parent, tr("Não deu para guardar"), why, error=True)

    ctx.chores.add(work, lambda _: _written(ctx, path, show=show), failed)


# --- one chart ------------------------------------------------------------------------------------


def copy_chart(ctx: AppContext, answer: Answer, chart: ChartAnswer) -> None:
    QGuiApplication.clipboard().setImage(paper.chart_picture(answer, chart, ctx.tokens))
    ctx.say(tr("Imagem copiada"))


def copy_table(ctx: AppContext, chart: ChartAnswer) -> None:
    """Separated by tabs, as spreadsheets and documents paste it."""
    head, body = chart.rows()
    QGuiApplication.clipboard().setText("\n".join("\t".join(line) for line in [head, *body]))
    ctx.say(tr("Dados copiados"))


def save_chart(ctx: AppContext, parent: QWidget, answer: Answer, chart: ChartAnswer) -> None:
    kinds = ((tr("Imagem PNG"), ".png"), (tr("Desenho SVG"), ".svg"))
    path = ask_path(parent, tr("Guardar imagem"), slug(chart.title), kinds)
    if path is None:
        return

    if path.suffix.lower() == ".svg":
        write(
            ctx, parent, path, lambda p: p.write_bytes(paper.chart_svg(answer, chart, ctx.tokens))
        )
    else:
        write_picture(ctx, parent, path, paper.chart_picture(answer, chart, ctx.tokens))


def save_chart_data(ctx: AppContext, parent: QWidget, chart: ChartAnswer) -> None:
    path = ask_path(parent, tr("Guardar os dados"), slug(chart.title), ((tr("Planilha"), ".csv"),))
    if path is not None:
        write(ctx, parent, path, lambda p: _text(p, BOM + export.chart_csv(chart)))


# --- the whole panel ------------------------------------------------------------------------------


def _name(answer: Answer) -> str:
    return slug(answer.board.name or tr("Análise"))


def save_pdf(ctx: AppContext, parent: QWidget, answers: Sequence[Answer], title: str = "") -> bool:
    name = slug(title) if title else _name(answers[0])
    path = ask_path(parent, tr("Guardar em PDF"), name, (("PDF", ".pdf"),))
    return path is not None and write(
        ctx, parent, path, lambda p: paper.write_pdf(answers, p, title), show=True
    )


def save_page(ctx: AppContext, parent: QWidget, answers: Sequence[Answer], title: str = "") -> bool:
    name = slug(title) if title else _name(answers[0])
    path = ask_path(parent, tr("Guardar página"), name, ((tr("Página da web"), ".html"),))
    return path is not None and write(
        ctx, parent, path, lambda p: _text(p, paper.page(answers, title)), show=True
    )


def save_board_picture(ctx: AppContext, parent: QWidget, answer: Answer,
                       tokens: Tokens | None = None) -> None:  # fmt: skip
    path = ask_path(parent, tr("Guardar imagem"), _name(answer), ((tr("Imagem PNG"), ".png"),))
    if path is not None:
        write_picture(ctx, parent, path, paper.board_picture(answer, tokens or ctx.tokens))


def copy_board(ctx: AppContext, answer: Answer) -> None:
    QGuiApplication.clipboard().setImage(paper.board_picture(answer, ctx.tokens))
    ctx.say(tr("Imagem copiada"))


def save_card(ctx: AppContext, parent: QWidget, answer: Answer) -> None:
    path = ask_path(parent, tr("Cartão para compartilhar"), _name(answer),
                    ((tr("Imagem PNG"), ".png"),))  # fmt: skip
    if path is not None:
        write_picture(ctx, parent, path, paper.share_card(answer, LIGHT), show=True)


def save_data(ctx: AppContext, parent: QWidget, answer: Answer) -> None:
    kinds = ((tr("Planilha com uma linha por medição"), ".csv"),
             (tr("Resumo em JSON, para programas"), ".json"))  # fmt: skip
    path = ask_path(parent, tr("Guardar os dados"), _name(answer), kinds)
    if path is None:
        return

    def save(target: Path) -> None:
        if target.suffix.lower() == ".json":
            _text(target, json.dumps(export.document(answer), ensure_ascii=False, indent=2))
        else:
            _text(target, BOM + export.runs_csv(answer))

    write(ctx, parent, path, save)


def save_board_file(ctx: AppContext, parent: QWidget, answer: Answer) -> None:
    path = ask_path(parent, tr("Guardar o painel"), _name(answer),
                    ((tr("Painel do ISP Bench"), ".json"),))  # fmt: skip
    if path is not None:
        write(ctx, parent, path, lambda p: _text(p, answer.board.dumps() + "\n"))


def open_board_file(parent: QWidget) -> str | None:
    """The text of a panel somebody saved."""
    chosen, _ = QFileDialog.getOpenFileName(
        parent, tr("Abrir um painel"), "", tr("Painel do ISP Bench") + " (*.json)"
    )
    if not chosen:
        return None
    path = Path(chosen)
    try:
        if path.stat().st_size > 1_000_000:
            raise OSError(tr("O arquivo é grande demais para ser um painel."))
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        dialogs.inform(parent, tr("Não deu para abrir"), str(exc), error=True)
        return None


__all__ = [
    "copy_board",
    "copy_chart",
    "copy_table",
    "open_board_file",
    "save_board_file",
    "save_board_picture",
    "save_card",
    "save_chart",
    "save_chart_data",
    "save_data",
    "save_page",
    "save_pdf",
]
