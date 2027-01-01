"""``ispbench analyze``: the panels of the analysis screen in the terminal or in a file, worked out
by the same code (docs/plano/12, 12.14)."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from rich.table import Table as Lines

from ispbench import textfmt
from ispbench.analysis.compare import Comparison, signed
from ispbench.cli.base import CliError, DbOption, app, console, write_json
from ispbench.environment import medium_named
from ispbench.explore import Board, Chart, Filter, Side, Table, View, export, fields, load, metrics
from ispbench.explore.answer import Answer, answer
from ispbench.explore.board import CHARTS, MOST_SIDES, loads
from ispbench.explore.filters import WHEN, parse, plain
from ispbench.explore.panels import READY, ready, usual
from ispbench.explore.table import speed_samples
from ispbench.i18n import tr
from ispbench.storage import Database

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

DRAWN = (".html", ".pdf", ".png")
DATA = (".json", ".csv")
MOST_LINES = 40


def _panel(db: Database, table: Table, name: str) -> Board:
    """A ready-made one, one of the person's or a file, by name."""
    if not name:
        return ready(usual(table), table)
    path = Path(name)
    if path.suffix.lower() == ".json" and path.is_file():
        try:
            return loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise CliError(f"{name}: {exc}") from exc
    wanted = plain(name)
    for item in db.boards.list():
        if plain(item.name) == wanted:
            try:
                return Board.from_dict(item.data).with_(name=item.name)
            except ValueError as exc:
                raise CliError(f"{item.name}: {exc}") from exc
    for panel in READY:
        if wanted in (panel.key, plain(panel.title)):
            return ready(panel.key, table)
    names = ", ".join([*(p.title for p in READY), *(b.name for b in db.boards.list())])
    raise CliError(tr("não conheço o painel “{name}”. Há: {names}").format(name=name, names=names))


def _filters(table: Table, texts: Sequence[str]) -> list[Filter]:
    try:
        return [parse(text, table) for text in texts]
    except ValueError as exc:
        raise CliError(str(exc)) from exc


def _side(table: Table, text: str) -> Side:
    """``Noite: hora=20,21; meio=cabo``."""
    name, colon, rest = text.partition(":")
    if not colon or not name.strip():
        raise CliError(
            tr("“{text}” não é um lado. Exemplo: --side 'Noite: hora=20,21,22; meio=cabo'").format(
                text=text
            )
        )
    return Side(name.strip(), tuple(_filters(table, [p for p in rest.split(";") if p.strip()])))


def _chart(text: str) -> Chart:
    wanted = plain(text)
    named = {chart: plain(tr(name)) for chart, (name, _) in CHARTS.items()}
    exact = [c for c, name in named.items() if wanted in (c.value, name)]
    close = exact or [c for c, name in named.items() if wanted and name.startswith(wanted)]
    if len(close) == 1:
        return close[0]
    names = ", ".join(f"{c.value} ({tr(name)})" for c, (name, _) in CHARTS.items())
    raise CliError(tr("não conheço o gráfico “{text}”. Há: {names}").format(text=text, names=names))


def _metric(text: str) -> str:
    found = metrics.find(text)
    if found is None:
        names = ", ".join(m.title for m in metrics.CATALOG.values())
        raise CliError(
            tr("não conheço a métrica “{text}”. Há: {names}").format(text=text, names=names)
        )
    return found.key


def _split(text: str) -> str:
    if plain(text) in ("nada", "tudo junto"):
        return ""
    if plain(text) in ("source", "cenario e conexao"):
        return "source"
    found = fields.find(text)
    if found is None:
        names = ", ".join(f.title for f in fields.FIELDS if f.split and f.key not in fields.HIDDEN)
        raise CliError(
            tr("não dá para separar por “{text}”. Há: {names}").format(text=text, names=names)
        )
    return found.key


def _views(board: Board, charts: list[str], wanted: list[str]) -> tuple[View, ...]:
    """The charts asked for, with the metrics asked for; without either, the ones of the panel."""
    keys = [_metric(m) for m in wanted]
    kinds = [_chart(c) for c in charts]
    if not keys and not kinds:
        return board.views
    if not kinds:
        kinds = [Chart.DAY, Chart.TIME, Chart.SPREAD]
    views = [View(chart, key) for key in keys or ["download_mbps"] for chart in kinds]
    if keys and Chart.DIFFERENCE in kinds:
        views = [v for v in views if v.chart is not Chart.DIFFERENCE]
        views.insert(0, View(Chart.DIFFERENCE, metrics=tuple(keys)))
    return tuple(views)


@app.command()
def analyze(
    panel: Annotated[
        str,
        typer.Argument(
            help="Painel pronto, painel seu ou arquivo .json guardado pelo app. Veja --list."
        ),
    ] = "",
    wanted: Annotated[
        list[str] | None,
        typer.Option(
            "--filter", "-f",
            help="Só as medições que passam, ex.: 'cômodo=Quarto,Sala', 'download>=100', "
            "'operadora!=Claro'. Repita para cruzar filtros.",
        ),
    ] = None,
    saved: Annotated[
        str | None, typer.Option("--saved", help="Filtros guardados no app, pelo nome.")
    ] = None,
    connection: Annotated[
        str | None, typer.Option("--connection", "-c", help="Só 'cabo' ou só 'wifi'.")
    ] = None,
    days: Annotated[
        int | None, typer.Option("--days", "-d", min=1, help="Só os últimos N dias.")
    ] = None,
    split: Annotated[
        str | None,
        typer.Option("--split", "-s", help="Um lado para cada: operadora, cômodo, banda, mês…"),
    ] = None,
    side: Annotated[
        list[str] | None,
        typer.Option("--side", help="Um lado com filtros próprios: 'Noite: hora=20,21'."),
    ] = None,
    metric: Annotated[
        list[str] | None, typer.Option("--metric", "-m", help="Que número olhar, ex.: latência.")
    ] = None,
    chart: Annotated[
        list[str] | None, typer.Option("--chart", help="Que gráfico, ex.: 'ao longo do dia'.")
    ] = None,
    even: Annotated[
        bool | None,
        typer.Option("--even/--no-even", help="Igualar as condições dos lados antes de comparar."),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(
            "--out", "-o", dir_okay=False,
            help="Guarda em um arquivo: .html, .pdf, .png, .json ou .csv (uma linha por medição).",
        ),
    ] = None,
    dark: Annotated[bool, typer.Option("--dark", help="Imagem com o tema escuro.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    show_list: Annotated[
        bool, typer.Option("--list", help="Mostra os painéis que existem e sai.")
    ] = False,
    db_path: DbOption = None,
) -> None:  # fmt: skip
    """Analisa as medições de qualquer ângulo: filtros, lados e gráficos, com a conclusão em
    palavras. Dá os mesmos números que a tela Análise do app."""
    if out is not None and out.suffix.lower() not in (*DRAWN, *DATA):
        raise CliError(
            tr("não sei gravar “{suffix}”: use .html, .pdf, .png, .json ou .csv").format(
                suffix=out.suffix
            )
        )
    with Database.open(db_path) as db:
        if show_list:
            _list(db)
            return
        table = load(db)
        board = _panel(db, table, panel)
        if saved is not None:
            item = next((f for f in db.filters.list() if plain(f.name) == plain(saved)), None)
            if item is None:
                names = ", ".join(f.name for f in db.filters.list()) or tr("nenhum")
                raise CliError(
                    tr("não há filtros guardados com o nome “{saved}”. Há: {names}").format(
                        saved=saved, names=names
                    )
                )
            for data in item.data.get("filters", ()):
                board = board.with_filter(Filter.from_dict(data))
        for found in _filters(table, wanted or []):
            board = board.with_filter(found)
        if days is not None:
            board = board.with_filter(Filter(WHEN, (f"last:{days}",)))
        if connection is not None:
            medium = medium_named(connection)
            if medium is None:
                raise CliError(
                    tr("“{connection}” não é um meio de conexão: use cabo ou wifi").format(
                        connection=connection
                    )
                )
            board = board.only(str(medium))
        if split is not None:
            board = board.with_(split=_split(split), picked=(), sides=(), reference="")
        if side:
            sides = tuple(_side(table, text) for text in side[:MOST_SIDES])
            board = board.with_(sides=sides, picked=(), reference="")
        if even is not None:
            board = board.with_(even=even)
        board = board.with_(views=_views(board, chart or [], metric or []))
        result = answer(table, board, samples=lambda ids: speed_samples(db, ids))
        if out is not None:
            _write(result, out, dark=dark)
    if out is not None:
        console.print(tr("Guardado em {out}").format(out=out), highlight=False)
    elif as_json:
        write_json(export.document(result))
    else:
        _print(result, tables=bool(chart))


def _list(db: Database) -> None:
    lines = Lines()
    lines.add_column(tr("Painel"))
    lines.add_column(tr("Responde"))
    for item in db.boards.list():
        lines.add_row(item.name, str(item.data.get("note", "")) or tr("Painel seu"))
    for panel in READY:
        lines.add_row(f"{panel.key} ({tr(panel.title)})", tr(panel.question))
    console.print(lines)


def _print(found: Answer, *, tables: bool) -> None:
    console.print(f"[bold]{found.board.name or tr('Análise')}[/]", highlight=False)
    console.print(found.trail, style="dim", highlight=False, markup=False)
    if not found.shown:
        console.print(tr("\nNenhuma medição passa por estes filtros."))
        return
    for each in found.sides:
        text = textfmt.runs_and_days(len(each.rows), each.days)
        console.print(f"  • {each.name} ({text})", highlight=False, markup=False)
    if found.headline:
        console.print(f"\n{found.headline}", style="bold", highlight=False, markup=False)
        console.print(found.detail, style="dim", highlight=False, markup=False)
    for notice in found.notices:
        console.print("[yellow]![/]", end=" ")
        console.print(notice.text, highlight=False, markup=False)
    if found.left_out:
        console.print(
            tr("Ficaram fora da comparação: {names}.").format(names="; ".join(found.left_out)),
            style="dim",
            highlight=False,
            markup=False,
        )
    differences = any(c.view.chart is Chart.DIFFERENCE for c in found.charts)
    for other, result in zip(found.sides[1:], found.comparisons, strict=False):
        if differences:
            console.print(_differences(found.sides[0].name, other.name, result))
    for chart in found.charts:
        if chart.view.chart is Chart.DIFFERENCE:
            continue
        console.print(f"\n{chart.title}", style="bold", highlight=False, markup=False)
        console.print(chart.finding or chart.empty or chart.question, highlight=False, markup=False)
        for note in chart.notes():
            console.print(note, style="dim", highlight=False, markup=False)
        if tables and chart.parts:
            head, body = chart.rows()
            lines = Lines(*head)
            for line in body[:MOST_LINES]:
                lines.add_row(*line)
            console.print(lines)
            if len(body) > MOST_LINES:
                rest = len(body) - MOST_LINES
                console.print(
                    tr("… e mais {rest} linhas: use --out para ter todas.").format(rest=rest),
                    style="dim",
                )


def _differences(reference: str, other: str, result: Comparison) -> Lines:
    lines = Lines(
        tr("Métrica"), reference, other, tr("Diferença"), tr("Margem de erro"), tr("Conclusão")
    )
    for item in result.measured:
        margin = "—"
        if item.ci_low is not None and item.ci_high is not None:
            margin = tr("{start} a {end}").format(
                start=signed(item.ci_low, item.unit), end=signed(item.ci_high, item.unit)
            )
        lines.add_row(
            item.label,
            textfmt.unit(item.value_a, item.unit),
            textfmt.unit(item.value_b, item.unit),
            "—" if item.diff is None else signed(item.diff, item.unit),
            margin,
            item.verdict(reference, other),
        )
    return lines


_running: list[QApplication] = []


def _write(found: Answer, path: Path, *, dark: bool) -> None:
    kind = path.suffix.lower()
    try:
        if kind == ".json":
            text = json.dumps(export.document(found), ensure_ascii=False, indent=2)
            path.write_text(text + "\n", encoding="utf-8")
            return
        if kind == ".csv":
            path.write_text("\ufeff" + export.runs_csv(found), encoding="utf-8", newline="")
            return
        # No window, not even a display: by SSH or from a timer there is none. Some desktops already
        # choose one for every program, and with none to open, Qt ends ours on the spot.
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError as exc:
            raise CliError(
                tr("para gravar desenhos é preciso ter o app instalado (PySide6)")
            ) from exc
        from ispbench.gui import fonts, theme
        from ispbench.gui.plots import paper

        if QApplication.instance() is None:
            _running.append(QApplication([]))
            if family := fonts.load():
                QApplication.setFont(family)
        tokens = theme.DARK if dark else theme.LIGHT
        if kind == ".pdf":
            paper.write_pdf([found], path)
        elif kind == ".html":
            path.write_text(paper.page([found]), encoding="utf-8")
        elif not paper.board_picture(found, tokens).save(str(path)):
            raise OSError(tr("não deu para gravar a imagem"))
    except OSError as exc:
        raise CliError(f"{path}: {exc}") from exc


__all__ = ["analyze"]
