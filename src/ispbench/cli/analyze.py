"""``ispbench compare`` and ``ispbench report``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from ispbench import textfmt
from ispbench.analysis.compare import OUTCOME_LABELS, Outcome, compare
from ispbench.analysis.metrics import run_metrics
from ispbench.analysis.periods import HOURS
from ispbench.analysis.periods import LABELS as PERIOD_LABELS
from ispbench.analysis.verdicts import builtin_thresholds, verdicts
from ispbench.cli.base import CliError, DbOption, app, console, write_json
from ispbench.cli.scenarios import resolve_scenario
from ispbench.domain import RunBundle
from ispbench.storage import Database

_OUTCOME_STYLE = {
    Outcome.A_BETTER: "bold",
    Outcome.B_BETTER: "bold",
    Outcome.SAME: "",
    Outcome.INCONCLUSIVE: "dim",
    Outcome.FEW_DATA: "dim",
    Outcome.NO_DATA: "dim",
}
_SHORT = {
    Outcome.A_BETTER: "A",
    Outcome.B_BETTER: "B",
    Outcome.SAME: "igual",
    Outcome.INCONCLUSIVE: "?",
    Outcome.FEW_DATA: "poucos dados",
    Outcome.NO_DATA: "—",
}


def _counted(db: Database, scenario_id: str) -> list[RunBundle]:
    """The runs of a scenario, without the ones the person set aside."""
    runs = db.runs.select(scenario_id=scenario_id, ignored=False)
    return db.runs.bundles([r.id for r in runs])


@app.command("compare")
def compare_command(
    first: Annotated[str, typer.Argument(help="Cenário A (ID ou título).")],
    second: Annotated[str, typer.Argument(help="Cenário B (ID ou título).")],
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Compara dois cenários, métrica por métrica, com intervalo de confiança."""
    with Database.open(db_path) as db:
        a = resolve_scenario(db, first)
        b = resolve_scenario(db, second)
        if a.id == b.id:
            raise CliError("escolha dois cenários diferentes")
        runs_a = [
            run_metrics(x)
            for x in db.runs.bundles(
                [r.id for r in db.runs.select(scenario_id=a.id, ignored=False)]
            )
        ]
        runs_b = [
            run_metrics(x)
            for x in db.runs.bundles(
                [r.id for r in db.runs.select(scenario_id=b.id, ignored=False)]
            )
        ]
    result = compare(runs_a, runs_b, name_a=a.title, name_b=b.title)
    if as_json:
        write_json(
            {
                "a": {"id": a.id, "title": a.title, "runs": result.n_a},
                "b": {"id": b.id, "title": b.title, "runs": result.n_b},
                "summary": result.summary(a.title, b.title),
                "period_warning": result.period_warning,
                "method_warning": result.method_warning,
                "metrics": [
                    {
                        "metric": m.metric,
                        "median_a": m.median_a,
                        "median_b": m.median_b,
                        "diff": m.diff,
                        "ci95": [m.ci_low, m.ci_high],
                        "threshold": m.threshold,
                        "outcome": str(m.outcome),
                        "n_a": m.n_a,
                        "n_b": m.n_b,
                    }
                    for m in result.metrics
                ],
                "by_period": {
                    str(period): {m.metric: str(m.outcome) for m in items}
                    for period, items in result.by_period.items()
                },
            }
        )
        return
    console.print(f"[bold]A[/] {a.title} ({result.n_a} medições)", highlight=False)
    console.print(f"[bold]B[/] {b.title} ({result.n_b} medições)", highlight=False)
    console.print(f"\n[bold]{result.summary(a.title, b.title)}[/]\n", highlight=False)
    table = Table()
    table.add_column("Métrica")
    table.add_column("A", justify="right")
    table.add_column("B", justify="right")
    table.add_column("B \N{MINUS SIGN} A", justify="right")
    table.add_column("Intervalo de 95%", justify="right")
    table.add_column("Conclusão")
    for m in result.measured:
        diff = "—" if m.diff is None else _signed(m.diff, m.unit)
        interval = (
            "—"
            if m.ci_low is None or m.ci_high is None
            else f"{_signed(m.ci_low, m.unit)} a {_signed(m.ci_high, m.unit)}"
        )
        style = _OUTCOME_STYLE[m.outcome]
        label = OUTCOME_LABELS[m.outcome]
        table.add_row(
            m.label,
            textfmt.unit(m.median_a, m.unit),
            textfmt.unit(m.median_b, m.unit),
            diff,
            interval,
            f"[{style}]{label}[/]" if style else label,
        )
    console.print(table)
    if result.not_measured:
        names = ", ".join(m.label for m in result.not_measured)
        console.print(f"Não medidos em um dos dois: {names}.", style="dim", highlight=False)
    for warning in (result.period_warning, result.method_warning):
        if warning:
            console.print(f"[yellow]![/] {warning}", highlight=False)
    if result.by_period:
        periods = list(result.by_period)
        by_period = Table(title="Por período (quem é melhor)", title_justify="left")
        by_period.add_column("Métrica")
        for period in periods:
            by_period.add_column(f"{PERIOD_LABELS[period].capitalize()} ({HOURS[period]})")
        for index, m in enumerate(result.measured):
            cells = []
            for period in periods:
                item = next(x for x in result.by_period[period] if x.metric == m.metric)
                style = _OUTCOME_STYLE[item.outcome]
                text = _SHORT[item.outcome]
                cells.append(f"[{style}]{text}[/]" if style else text)
            by_period.add_row(m.label, *cells, end_section=index == len(result.measured) - 1)
        console.print(by_period)


def _signed(value: float, unit: str) -> str:
    return ("+" if value >= 0 else "\N{MINUS SIGN}") + textfmt.unit(abs(value), unit)


@app.command()
def verdict(
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Cenário (ID ou título).")
    ] = None,
    db_path: DbOption = None,
) -> None:
    """Diz se a conexão de um cenário serve para cada uso: navegar, vídeo, chamadas, jogos."""
    with Database.open(db_path) as db:
        chosen = resolve_scenario(db, scenario)
        bundles = db.runs.bundles(
            [r.id for r in db.runs.select(scenario_id=chosen.id, ignored=False)]
        )
    runs = [run_metrics(b) for b in bundles]
    nat = next(
        (
            str(b.run.context["nat"]["type"])
            for b in bundles
            if isinstance(b.run.context.get("nat"), dict)
        ),
        None,
    )
    thresholds = builtin_thresholds()
    console.print(f"[bold]{chosen.title}[/] · {len(runs)} medições", highlight=False)
    for group, rules in (
        ("Por uso", thresholds.uses),
        ("Jogos", thresholds.games),
        ("Chamadas", thresholds.calls),
    ):
        console.print(f"\n[bold]{group}[/]")
        for v in verdicts(runs, rules, nat_type=nat):
            dots = (
                "●" * (v.level.value + 1) + "○" * (3 - v.level.value)
                if v.level is not None
                else "····"
            )
            console.print(f"  {dots}  {v.sentence}", highlight=False)


@app.command()
def report(
    output: Annotated[Path, typer.Argument(help="Arquivo HTML a criar.")],
    scenario: Annotated[
        list[str] | None,
        typer.Option("--scenario", "-s", help="Cenários (pode repetir; padrão: todos os ativos)."),
    ] = None,
    title: Annotated[
        str, typer.Option("--title", help="Título do relatório.")
    ] = "Qualidade da internet",
    db_path: DbOption = None,
) -> None:
    """Gera um relatório HTML para ler, imprimir ou anexar numa reclamação.

    O arquivo não carrega nada da internet: abre em qualquer navegador, mesmo sem conexão.
    """
    from ispbench.reports.html import build

    with Database.open(db_path) as db:
        chosen = [resolve_scenario(db, q) for q in scenario] if scenario else db.scenarios.list()
        if not chosen:
            raise CliError("não há cenários para o relatório")
        html = build(db, chosen, title=title)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    console.print(f"Relatório com {len(chosen)} cenários em {output}")
