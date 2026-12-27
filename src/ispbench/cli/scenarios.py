"""``ispbench scenario``: what is being evaluated. Each scenario has a title and a description."""

from __future__ import annotations

import contextlib
import dataclasses
from enum import StrEnum
from typing import Annotated, Any

import typer
from rich.table import Table

from ispbench import textfmt
from ispbench.campaigns import service
from ispbench.campaigns.schedule import SchedulerError, system_scheduler
from ispbench.cli.base import CliError, DbOption, console, scenario_app, write_json
from ispbench.domain import AccessTech, Medium, Scenario, WifiStandard, new_id
from ispbench.domain.clock import utc_now
from ispbench.labels import MEDIUM_LABELS, STANDARD_LABELS, describe
from ispbench.storage import Database


class Band(StrEnum):
    B24 = "2.4"
    B5 = "5"
    B6 = "6"


def resolve_scenario(db: Database, query: str | None, *, create_default: bool = False) -> Scenario:
    """The scenario named by ``query`` (id, short id or title). Without one, the only scenario
    there is; with ``create_default``, a first scenario is created when there is none."""
    if query:
        found = db.scenarios.find(query)
        if not found:
            raise CliError(f"nenhum cenário corresponde a “{query}”. Veja: ispbench scenario list")
        if len(found) > 1:
            names = "; ".join(f"{s.title} ({textfmt.short_id(s.id)})" for s in found[:5])
            raise CliError(f"mais de um cenário corresponde a “{query}”: {names}")
        return found[0]
    active = db.scenarios.list()
    if len(active) == 1:
        return active[0]
    if not active:
        if not create_default:
            raise CliError('ainda não há cenários. Crie um com: ispbench scenario add "Título"')
        now = utc_now()
        scenario = Scenario(
            id=new_id(),
            title="Minha conexão",
            description="Criado na primeira medição. Edite com: ispbench scenario edit",
            medium=Medium.ANY,
            created_at=now,
            updated_at=now,
        )
        db.scenarios.add(scenario)
        console.print(f"Criei o cenário “{scenario.title}” para guardar esta medição.")
        return scenario
    raise CliError("há mais de um cenário; diga qual com --scenario. Veja: ispbench scenario list")


TitleArg = Annotated[str, typer.Argument(help='Título, ex.: "Claro 500 Mega · Wi-Fi 6E · Sala".')]
DescriptionOpt = Annotated[str | None, typer.Option("--description", "-d", help="Descrição livre.")]
IspOpt = Annotated[str | None, typer.Option("--isp", help="Operadora, ex.: Claro.")]
AccessOpt = Annotated[AccessTech | None, typer.Option("--access", help="Tecnologia de acesso.")]
PlanDownOpt = Annotated[
    float | None, typer.Option("--plan-down", help="Download contratado, em Mbps.", min=0)
]
PlanUpOpt = Annotated[
    float | None, typer.Option("--plan-up", help="Upload contratado, em Mbps.", min=0)
]
MediumOpt = Annotated[
    Medium | None,
    typer.Option(
        "--medium",
        help="Conexão que o cenário mede; any aceita todas, cada uma com os seus números (padrão).",
    ),
]
StandardOpt = Annotated[WifiStandard | None, typer.Option("--wifi", help="Padrão do Wi-Fi.")]
BandOpt = Annotated[Band | None, typer.Option("--band", help="Banda do Wi-Fi, em GHz.")]
RouterOpt = Annotated[str | None, typer.Option("--router", help="Roteador, ex.: TP-Link AX55.")]
LocationOpt = Annotated[str | None, typer.Option("--location", help="Lugar, ex.: Escritório.")]
DeviceOpt = Annotated[str | None, typer.Option("--device", help="Computador, ex.: Notebook.")]
TagOpt = Annotated[list[str] | None, typer.Option("--tag", help="Etiqueta (pode repetir).")]


def _changes(**values: Any) -> dict[str, Any]:
    changes = {k: v for k, v in values.items() if v is not None}
    if "wifi_band_ghz" in changes:
        changes["wifi_band_ghz"] = float(changes["wifi_band_ghz"])
    if "tags" in changes:
        changes["tags"] = tuple(dict.fromkeys(changes["tags"]))
    return changes


@scenario_app.command("list")
def scenario_list(
    archived: Annotated[bool, typer.Option("--archived", help="Inclui os arquivados.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Lista os cenários e quantas medições cada um tem."""
    with Database.open(db_path) as db:
        scenarios = db.scenarios.list(include_archived=archived)
        counts = {s.id: db.runs.count(s.id) for s in scenarios}

    if as_json:
        write_json(
            [
                {
                    "id": s.id,
                    "title": s.title,
                    "isp_name": s.isp_name,
                    "medium": str(s.medium),
                    "origin": str(s.origin),
                    "archived": s.archived,
                    "runs": counts[s.id],
                }
                for s in scenarios
            ]
        )
        return
    if not scenarios:
        console.print('Nenhum cenário ainda. Crie um com: ispbench scenario add "Título"')
        return
    table = Table()
    table.add_column("Cenário")
    table.add_column("Operadora")
    table.add_column("Meio")
    table.add_column("Medições", justify="right")
    table.add_column("ID", style="dim")
    for s in scenarios:
        title = s.title + (" [dim](arquivado)[/]" if s.archived else "")
        medium = STANDARD_LABELS[s.wifi_standard] if s.wifi_standard else MEDIUM_LABELS[s.medium]
        table.add_row(title, s.isp_name or "—", medium, str(counts[s.id]), s.id)
    console.print(table)


@scenario_app.command("add")
def scenario_add(
    title: TitleArg,
    description: DescriptionOpt = None,
    isp: IspOpt = None,
    access: AccessOpt = None,
    plan_down: PlanDownOpt = None,
    plan_up: PlanUpOpt = None,
    medium: MediumOpt = None,
    wifi: StandardOpt = None,
    band: BandOpt = None,
    router: RouterOpt = None,
    location: LocationOpt = None,
    device: DeviceOpt = None,
    tag: TagOpt = None,
    db_path: DbOption = None,
) -> None:
    """Cria um cenário: uma operadora, um plano, um lugar."""
    now = utc_now()
    if medium is None:
        medium = Medium.WIFI if (wifi or band) else Medium.ANY
    values = _changes(
        description=description,
        isp_name=isp,
        access_tech=access,
        plan_down_mbps=plan_down,
        plan_up_mbps=plan_up,
        wifi_standard=wifi,
        wifi_band_ghz=band.value if band else None,
        router_label=router,
        location_label=location,
        device_label=device,
        tags=tag,
    )
    try:
        scenario = Scenario(
            id=new_id(),
            title=title.strip(),
            medium=medium,
            created_at=now,
            updated_at=now,
            **values,
        )
    except ValueError as exc:
        raise CliError(str(exc)) from exc
    with Database.open(db_path) as db:
        db.scenarios.add(scenario)
    console.print(f"Cenário criado: [bold]{scenario.title}[/] ({scenario.id})")


@scenario_app.command("show")
def scenario_show(
    scenario: Annotated[str, typer.Argument(help="ID, começo do ID ou título.")],
    as_json: Annotated[bool, typer.Option("--json", help="Saída em JSON.")] = False,
    db_path: DbOption = None,
) -> None:
    """Mostra um cenário."""
    with Database.open(db_path) as db:
        found = resolve_scenario(db, scenario)
        runs = db.runs.count(found.id)
    data = {k: _plain(v) for k, v in dataclasses.asdict(found).items()}
    data["runs"] = runs
    if as_json:
        write_json(data)
        return
    console.print(f"[bold]{found.title}[/]")
    if found.description:
        console.print(found.description)
    console.print(describe(found), highlight=False)
    console.print(f"{runs} medições · origem: {found.origin} · ID {found.id}", style="dim")


def _plain(value: Any) -> Any:
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, StrEnum):
        return str(value)
    return value


@scenario_app.command("edit")
def scenario_edit(
    scenario: Annotated[str, typer.Argument(help="ID, começo do ID ou título.")],
    title: Annotated[str | None, typer.Option("--title", "-t", help="Novo título.")] = None,
    description: DescriptionOpt = None,
    isp: IspOpt = None,
    access: AccessOpt = None,
    plan_down: PlanDownOpt = None,
    plan_up: PlanUpOpt = None,
    medium: MediumOpt = None,
    wifi: StandardOpt = None,
    band: BandOpt = None,
    router: RouterOpt = None,
    location: LocationOpt = None,
    device: DeviceOpt = None,
    tag: TagOpt = None,
    db_path: DbOption = None,
) -> None:
    """Altera um cenário. Só muda o que for informado."""
    changes = _changes(
        title=title.strip() if title else None,
        description=description,
        isp_name=isp,
        access_tech=access,
        plan_down_mbps=plan_down,
        plan_up_mbps=plan_up,
        medium=medium,
        wifi_standard=wifi,
        wifi_band_ghz=band.value if band else None,
        router_label=router,
        location_label=location,
        device_label=device,
        tags=tag,
    )
    if not changes:
        raise CliError("nada para mudar: informe pelo menos uma opção (veja --help)")
    with Database.open(db_path) as db:
        found = resolve_scenario(db, scenario)
        try:
            updated = dataclasses.replace(found, **changes, updated_at=utc_now())
        except ValueError as exc:
            raise CliError(str(exc)) from exc
        db.scenarios.update(updated)
    console.print(f"Cenário atualizado: [bold]{updated.title}[/]")


@scenario_app.command("archive")
def scenario_archive(
    scenario: Annotated[str, typer.Argument(help="ID, começo do ID ou título.")],
    undo: Annotated[bool, typer.Option("--undo", help="Tira do arquivo.")] = False,
    db_path: DbOption = None,
) -> None:
    """Arquiva um cenário: some das listas, mas as medições continuam guardadas."""
    with Database.open(db_path) as db:
        found = resolve_scenario(db, scenario)
        db.scenarios.update(dataclasses.replace(found, archived=not undo, updated_at=utc_now()))
    verb = "desarquivado" if undo else "arquivado"
    console.print(f"Cenário {verb}: [bold]{found.title}[/]")


@scenario_app.command("remove")
def scenario_remove(
    scenario: Annotated[str, typer.Argument(help="ID, começo do ID ou título.")],
    yes: Annotated[bool, typer.Option("--yes", help="Confirma sem perguntar.")] = False,
    db_path: DbOption = None,
) -> None:
    """Apaga um cenário e todas as medições dele. Não dá para desfazer."""
    with Database.open(db_path) as db:
        found = resolve_scenario(db, scenario)
        runs = db.runs.count(found.id)
        if not yes and not typer.confirm(
            f"Apagar “{found.title}” e as {runs} medições dele? Não dá para desfazer."
        ):
            raise typer.Exit(1)
        if db.campaigns.list(scenario_id=found.id):
            with contextlib.suppress(SchedulerError):
                service.unschedule_all(db, system_scheduler(), found.id)
        db.scenarios.delete(found.id)
    console.print(f"Cenário apagado: {found.title} ({runs} medições).")
