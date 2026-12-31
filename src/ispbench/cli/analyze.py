"""``ispbench compare`` and ``ispbench report``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from ispbench import textfmt
from ispbench.analysis.compare import OUTCOME_LABELS, Outcome, compare
from ispbench.analysis.periods import HOURS
from ispbench.analysis.periods import LABELS as PERIOD_LABELS
from ispbench.analysis.verdicts import builtin_thresholds, verdicts
from ispbench.cli.base import CliError, DbOption, app, console, write_json
from ispbench.cli.scenarios import resolve_scenario
from ispbench.domain import Scenario
from ispbench.environment import connection_of, medium_named
from ispbench.i18n import N_, tr
from ispbench.labels import MEDIUM_LABELS
from ispbench.services import Side, connections, nat_type, same_room, sides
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
    Outcome.A_BETTER: N_("A"),
    Outcome.B_BETTER: N_("B"),
    Outcome.SAME: N_("igual"),
    Outcome.INCONCLUSIVE: N_("?"),
    Outcome.FEW_DATA: N_("poucos dados"),
    Outcome.NO_DATA: N_("—"),
}


ConnectionOption = Annotated[
    str | None,
    typer.Option(
        "--connection",
        "-c",
        help='Só as medições de uma conexão: "cabo", "wifi" ou uma exata, como "Wi-Fi 6".',
    ),
]


RoomOption = Annotated[
    str | None, typer.Option("--room", "-r", help="Só as medições deste cômodo, ex.: Quarto.")
]


def _sides(
    db: Database, scenario: Scenario, connection: str | None, room: str | None = None
) -> list[Side]:
    """The connections of a scenario, each with its runs, or the only one asked for."""
    wanted_room = same_room(db, scenario.id, room)
    found = sides(db, scenario, lan=True, room=wanted_room)
    if wanted_room is not None and not any(s.items for s in found):
        rooms = ", ".join(db.runs.rooms(scenario.id)) or tr("nenhum")
        raise CliError(
            tr("“{title}” não foi medido em “{room}”. Cômodos: {rooms}").format(
                title=scenario.title, room=wanted_room, rooms=rooms
            )
        )
    if connection is None:
        return found
    medium = medium_named(connection)
    if medium is not None:
        one = sides(db, scenario, lan=True, room=wanted_room, medium=medium)
        items = tuple(m for side in one for m in side.items)
        if items:
            name = tr(MEDIUM_LABELS[medium]) if len(one) > 1 else connections(items)[0].name
            items = tuple(sorted(items, key=lambda m: m.run.started_at, reverse=True))
            title = scenario.title if wanted_room is None else f"{scenario.title} · {room}"
            key = f"{scenario.id}|{medium}"
            return [Side(key, f"{title} · {name}", scenario, name, items)]
    wanted = connection.casefold()
    for side in found:
        name = side.connection or (connections(side.items)[0].name if side.items else "")
        if name.casefold().startswith(wanted):
            return [side]
    names = ", ".join(s.connection for s in found if s.connection) or tr("uma só")
    raise CliError(
        tr("“{title}” não tem medições por “{connection}”. Tem: {names}").format(
            title=scenario.title, connection=connection, names=names
        )
    )


@app.command("compare")
def compare_command(
    first: Annotated[str, typer.Argument(help="Cenário A (ID ou título).")],
    second: Annotated[
        str | None,
        typer.Argument(
            help="Cenário B (ID ou título). Sem ele, compara duas conexões do cenário A."
        ),
    ] = None,
    connection: ConnectionOption = None,
    against: Annotated[
        str | None,
        typer.Option("--against", help="Com um cenário só: a conexão do lado B."),
    ] = None,
    room: RoomOption = None,
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Compara dois cenários, ou duas conexões de um cenário (cabo e Wi-Fi), métrica por métrica,
    com intervalo de confiança."""
    with Database.open(db_path) as db:
        one = resolve_scenario(db, first)
        other = resolve_scenario(db, second) if second is not None else one
        if second is not None and one.id == other.id:
            raise CliError(
                tr("escolha dois cenários diferentes, ou um só para comparar as conexões")
            )
        if second is None:
            a, b = _two_connections(db, one, connection, against, room)
        else:
            a, b = (_only_side(db, s, connection, room) for s in (one, other))
    result = compare(
        [m.metrics for m in a.items], [m.metrics for m in b.items], name_a=a.name, name_b=b.name
    )
    if as_json:
        write_json(
            {
                "a": _side_dict(a, result.n_a, result.days_a),
                "b": _side_dict(b, result.n_b, result.days_b),
                "summary": result.summary(a.name, b.name),
                "period_warning": result.period_warning,
                "method_warning": result.method_warning,
                "metrics": [
                    {
                        "metric": m.metric,
                        "value_a": m.value_a,
                        "value_b": m.value_b,
                        "diff": m.diff,
                        "ci95": [m.ci_low, m.ci_high],
                        "threshold": m.threshold,
                        "outcome": str(m.outcome),
                        "n_a": m.n_a,
                        "n_b": m.n_b,
                        "days_a": m.days_a,
                        "days_b": m.days_b,
                        "days_needed": m.days_needed,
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
    for letter, side, runs, days in (
        ("A", a, result.n_a, result.days_a),
        ("B", b, result.n_b, result.days_b),
    ):
        console.print(
            f"[bold]{letter}[/] {side.name} ({textfmt.runs_and_days(runs, days)})", highlight=False
        )
    console.print(f"\n[bold]{result.summary(a.name, b.name)}[/]\n", highlight=False)
    table = Table()
    table.add_column(tr("Métrica"))
    table.add_column("A", justify="right")
    table.add_column("B", justify="right")
    table.add_column("B \N{MINUS SIGN} A", justify="right")
    table.add_column(tr("Intervalo de 95%"), justify="right")
    table.add_column(tr("Conclusão"))
    for m in result.measured:
        diff = "—" if m.diff is None else _signed(m.diff, m.unit)
        interval = (
            "—"
            if m.ci_low is None or m.ci_high is None
            else tr("{start} a {end}").format(
                start=_signed(m.ci_low, m.unit), end=_signed(m.ci_high, m.unit)
            )
        )
        style = _OUTCOME_STYLE[m.outcome]
        label = tr(OUTCOME_LABELS[m.outcome])
        table.add_row(
            m.label,
            textfmt.unit(m.value_a, m.unit),
            textfmt.unit(m.value_b, m.unit),
            diff,
            interval,
            f"[{style}]{label}[/]" if style else label,
        )
    console.print(table)
    if result.not_measured:
        names = ", ".join(m.label for m in result.not_measured)
        console.print(
            tr("Não medidos em um dos dois: {names}.").format(names=names),
            style="dim",
            highlight=False,
        )
    for warning in (result.period_warning, result.method_warning):
        if warning:
            console.print(f"[yellow]![/] {warning}", highlight=False)
    if result.by_period:
        periods = list(result.by_period)
        by_period = Table(title=tr("Por período (quem é melhor)"), title_justify="left")
        by_period.add_column(tr("Métrica"))
        for period in periods:
            by_period.add_column(f"{PERIOD_LABELS[period].capitalize()} ({HOURS[period]})")
        for index, m in enumerate(result.measured):
            cells = []
            for period in periods:
                item = next(x for x in result.by_period[period] if x.metric == m.metric)
                style = _OUTCOME_STYLE[item.outcome]
                text = tr(_SHORT[item.outcome])
                cells.append(f"[{style}]{text}[/]" if style else text)
            by_period.add_row(m.label, *cells, end_section=index == len(result.measured) - 1)
        console.print(by_period)


def _two_connections(
    db: Database,
    scenario: Scenario,
    first: str | None,
    second: str | None,
    room: str | None = None,
) -> tuple[Side, Side]:
    found = _sides(db, scenario, None, room)
    if len(found) < 2:
        raise CliError(
            tr(
                "“{title}” só foi medido por uma conexão; meça também por outra, ou informe um "
                "segundo cenário"
            ).format(title=scenario.title)
        )
    a = _sides(db, scenario, first, room)[0] if first else None
    b = _sides(db, scenario, second, room)[0] if second else None
    left = [s for s in found if s.key not in {x.key for x in (a, b) if x is not None}]
    a = a or left.pop(0)
    b = b or left.pop(0)
    if a.key == b.key:
        raise CliError(tr("escolha duas conexões diferentes"))
    return a, b


def _only_side(
    db: Database, scenario: Scenario, connection: str | None, room: str | None = None
) -> Side:
    found = _sides(db, scenario, connection, room)
    if len(found) > 1 and scenario.only_one_medium:
        # A run made by mistake on the Wi-Fi does not speak for a scenario about the cable.
        media = [connection_of(s.items[0].run) for s in found]
        own = [s for s, k in zip(found, media, strict=True) if k and k.medium is scenario.medium]
        found = own if len(own) == 1 else found
    if len(found) > 1:
        names = ", ".join(s.connection for s in found if s.connection)
        raise CliError(
            tr(
                "“{title}” foi medido por mais de uma conexão ({names}): escolha uma com "
                "--connection"
            ).format(title=scenario.title, names=names)
        )
    return found[0]


def _side_dict(side: Side, runs: int, days: int) -> dict[str, object]:
    return {
        "id": side.scenario.id,
        "title": side.scenario.title,
        "connection": side.connection,
        "runs": runs,
        "days": days,
    }


def _signed(value: float, unit: str) -> str:
    return ("+" if value >= 0 else "\N{MINUS SIGN}") + textfmt.unit(abs(value), unit)


@app.command()
def verdict(
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Cenário (ID ou título).")
    ] = None,
    connection: ConnectionOption = None,
    room: RoomOption = None,
    db_path: DbOption = None,
) -> None:
    """Diz se a conexão de um cenário serve para cada uso: navegar, vídeo, chamadas, jogos."""
    with Database.open(db_path) as db:
        found = _sides(db, resolve_scenario(db, scenario), connection, room)
    for index, side in enumerate(found):
        if index:
            console.print()
        _print_verdicts(side)


def _print_verdicts(side: Side) -> None:
    runs = [m.metrics for m in side.items]
    nat = nat_type(side.items)
    thresholds = builtin_thresholds()
    console.print(
        tr("[bold]{name}[/] · {n} medições").format(name=side.name, n=len(runs)),
        highlight=False,
    )
    for group, rules in (
        (tr("Por uso"), thresholds.uses),
        (tr("Jogos"), thresholds.games),
        (tr("Chamadas"), thresholds.calls),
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
            raise CliError(tr("não há cenários para o relatório"))
        html = build(db, chosen, title=title)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    console.print(tr("Relatório com {n} cenários em {output}").format(n=len(chosen), output=output))
