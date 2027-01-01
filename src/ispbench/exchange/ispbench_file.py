"""The ``.ispbench`` file: backup, moving to another computer, sending to someone to compare
(docs/plano/04-dados.md, 4.6).

It is an SQLite database with the app's own schema, holding only the chosen scenarios, without
``run_private`` (SSID and BSSID), plus an ``export_meta`` table. Ids are global, so importing the
same file twice adds nothing the second time, and the data comes back exactly as it left.

A file received from someone else is untrusted: a crafted SQLite file is a known attack vector
(docs/plano/08-engenharia.md, 8.8). Before reading it, the import copies it to a private folder,
opens the copy read-only with SQLite's defensive mode and ``trusted_schema=OFF``, runs an
integrity check, and compares every table and column with the schema this app creates. Rows then
go through the domain classes, which validate every value, before touching the user's database.
"""

from __future__ import annotations

import dataclasses
import ipaddress
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ispbench import __version__
from ispbench.domain import (
    Campaign,
    FloorPlan,
    Milestone,
    Outage,
    PortDrop,
    RouteTrace,
    RunBundle,
    Scenario,
    WatchSpan,
)
from ispbench.domain.clock import utc_now
from ispbench.i18n import tr
from ispbench.storage import Database, migrations, transaction
from ispbench.storage.database import connect
from ispbench.storage.observations import MilestoneRepository, OutageRepository, PortRepository
from ispbench.storage.repositories import (
    CampaignRepository,
    FloorPlanRepository,
    RunRepository,
    ScenarioRepository,
)

FORMAT_VERSION = 1
MAX_BYTES = 2 * 1024**3
SQLITE_HEADER = b"SQLite format 3\x00"
SUFFIX = ".ispbench"


class InvalidExportError(ValueError):
    """The file is not a ``.ispbench`` this app can read, or it was tampered with."""


@dataclass(frozen=True, slots=True)
class ExportOptions:
    scenario_ids: tuple[str, ...] | None = None
    """``None`` exports every scenario, archived ones included."""
    trim_route_hops: int = 2
    include_notes: bool = True
    """Titles, notes, tags and rooms of the runs, the events and the floor plans (the title and the
    description of the scenario always go)."""
    include_runs: bool = True
    """Without them, and without the outages, it is the start of a scenario for another computer
    to go on with (``kit``)."""
    campaigns: tuple[Campaign, ...] = ()
    """More schedules to go along, of the scenarios exported."""


@dataclass(frozen=True, slots=True)
class ExportReport:
    path: Path
    scenarios: int
    runs: int


@dataclass(slots=True)
class ImportReport:
    path: Path
    format_version: int = 0
    exported_at: str | None = None
    app_version: str | None = None
    scenarios_added: list[str] = field(default_factory=list)
    scenarios_existing: list[str] = field(default_factory=list)
    runs_added: int = 0
    runs_existing: int = 0


# --- export ---------------------------------------------------------------------------------------


def trim_route(trace: RouteTrace, public_hops: int) -> RouteTrace:
    """Hide the addresses of the first ``public_hops`` public hops: they can point to the region
    where the person lives (docs/plano/04-dados.md, 4.7). The times stay."""
    if public_hops <= 0:
        return trace
    hidden: set[int] = set()
    for hop in sorted(trace.hops, key=lambda h: h.hop):
        if len(hidden) >= public_hops and hop.hop not in hidden:
            break
        if hop.address is not None and _is_public(hop.address):
            hidden.add(hop.hop)
    hops = tuple(
        dataclasses.replace(h, address=None, hostname=None, asn=None) if h.hop in hidden else h
        for h in trace.hops
    )
    return dataclasses.replace(trace, hops=hops)


def _is_public(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def anonymize(bundle: RunBundle, options: ExportOptions) -> RunBundle:
    run, computer = bundle.run, bundle.computer
    if not options.include_notes:
        run = dataclasses.replace(
            run, title=None, notes="", room=None, spot=None, plan_id=None, floor=None, tags=()
        )
        if computer is not None:  # its name is also something the person wrote
            computer = dataclasses.replace(computer, name=None)
    return dataclasses.replace(
        bundle,
        run=run,
        computer=computer,
        private=None,
        routes=tuple(trim_route(t, options.trim_route_hops) for t in bundle.routes),
    )


def export_file(db: Database, path: Path, options: ExportOptions | None = None) -> ExportReport:
    options = options or ExportOptions()
    scenarios = db.scenarios.list(include_archived=True)
    if options.scenario_ids is not None:
        wanted = set(options.scenario_ids)
        scenarios = [s for s in scenarios if s.id in wanted]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ispbench-export-") as folder:
        temporary = Path(folder) / "export.ispbench"
        runs = 0
        with Database.open(temporary) as target:
            conn = target.conn
            conn.execute("PRAGMA journal_mode = DELETE")
            campaigns: set[str] = set()
            with transaction(conn):
                for scenario in scenarios:
                    plan = db.plans.get(scenario.plan_id) if options.include_notes else None
                    if plan is not None:
                        target.plans.insert(plan)
                    shared = scenario.to_share()
                    target.scenarios.insert(
                        dataclasses.replace(shared, plan_id=plan.id if plan else None)
                    )
                    for campaign in db.campaigns.list(scenario_id=scenario.id):
                        if not options.include_notes:
                            campaign = dataclasses.replace(campaign, room=None)
                        target.campaigns.insert(campaign)
                        campaigns.add(campaign.id)
                    for campaign in options.campaigns:
                        if campaign.scenario_id == scenario.id and campaign.id not in campaigns:
                            target.campaigns.insert(campaign)
                            campaigns.add(campaign.id)
                    if not options.include_runs:
                        continue
                    for span in db.outages.spans(scenario.id):
                        target.outages.insert_span(span)
                    for outage in db.outages.list(scenario.id):
                        if outage.ended_at is not None:  # how long it took is not known yet
                            target.outages.insert(outage)
                    for drop in db.ports.list(scenario.id):
                        if drop.ended_at is not None:
                            target.ports.insert(drop)
                going = {s.id for s in scenarios} | {None}
                for event in db.milestones.list() if options.include_notes else ():
                    if event.scenario_id in going:
                        target.milestones.insert(event)
                for scenario in scenarios if options.include_runs else ():
                    for run in db.runs.select(scenario_id=scenario.id, newest_first=False):
                        bundle = db.runs.bundle(run.id, samples=True)
                        if bundle is None:
                            continue
                        if bundle.run.campaign_id not in campaigns:
                            # A run moved here from a scenario that is not going along.
                            run = dataclasses.replace(run, campaign_id=None)
                            bundle = dataclasses.replace(bundle, run=run)
                        target.runs.insert(anonymize(bundle, options))
                        runs += 1
                conn.execute(
                    "CREATE TABLE export_meta "
                    "(key TEXT NOT NULL PRIMARY KEY, value TEXT NOT NULL) STRICT"
                )
                meta = {
                    "format_version": str(FORMAT_VERSION),
                    "schema_version": str(migrations.user_version(conn)),
                    "exported_at": utc_now(),
                    "app_version": __version__,
                    "trim_route_hops": str(options.trim_route_hops),
                    "include_notes": "1" if options.include_notes else "0",
                    "scenarios": str(len(scenarios)),
                    "runs": str(runs),
                }
                conn.executemany("INSERT INTO export_meta (key, value) VALUES (?, ?)", meta.items())
            conn.execute("VACUUM")
        shutil.move(temporary, path)
    return ExportReport(path=path, scenarios=len(scenarios), runs=runs)


def kit(db: Database, path: Path, scenario: Scenario, campaign: Campaign | None) -> ExportReport:
    """For the computer of the other home: the scenario and its schedule, with nothing measured.
    What it measures comes back in a file of its own, to the same scenario."""
    options = ExportOptions(scenario_ids=(scenario.id,), include_notes=False, include_runs=False,
                            campaigns=() if campaign is None else (campaign,))  # fmt: skip
    return export_file(db, path, options)


# --- import ---------------------------------------------------------------------------------------


def _expected_schema(
    version: int,
) -> tuple[dict[str, list[tuple[str, str, int, int]]], set[str]]:
    """Tables and columns of a schema version (``(name, type, notnull, pk)`` per column), and the
    names of its indexes."""
    conn = connect(":memory:")
    try:
        migrations.migrate(conn, backup_dir=None, up_to=version)
        return _schema(conn), _indexes(conn)
    finally:
        conn.close()


def _indexes(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_schema WHERE type = 'index' AND name NOT LIKE 'sqlite_autoindex_%'"
    )
    return {row[0] for row in rows}


def _schema(conn: sqlite3.Connection) -> dict[str, list[tuple[str, str, int, int]]]:
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    schema = {}
    for table in tables:
        columns = conn.execute(f"PRAGMA table_info({_quote(table)})").fetchall()
        schema[table] = [(c[1], c[2].upper(), c[3], c[5]) for c in columns]
    return schema


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def open_untrusted(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    conn.execute("PRAGMA trusted_schema = OFF")
    conn.execute("PRAGMA cell_size_check = ON")
    conn.row_factory = sqlite3.Row
    return conn


def check_schema(
    conn: sqlite3.Connection, extra: dict[str, list[tuple[str, str, int, int]]]
) -> None:
    """Exactly the tables this app created in the version the file says, and ``extra``."""
    check = conn.execute("PRAGMA quick_check").fetchone()
    if check is None or check[0] != "ok":
        raise InvalidExportError(tr("o arquivo está corrompido"))
    others = conn.execute(
        "SELECT type, name FROM sqlite_schema WHERE type NOT IN ('table', 'index')"
    ).fetchall()
    if others:
        raise InvalidExportError(
            tr("o arquivo tem objetos que um do ISP Bench não tem: ")
            + ", ".join(f"{r[0]} {r[1]}" for r in others)
        )
    version = migrations.user_version(conn)
    if 0 < version < migrations.BASE:
        raise InvalidExportError(
            tr(
                "o arquivo é de uma versão do app anterior à 0.9. Abra-o com a 0.9.1 e salve de "
                "novo: {page}"
            ).format(page=migrations.BRIDGE)
        )
    if not migrations.BASE <= version <= migrations.latest_version():
        raise InvalidExportError(
            tr(
                "o arquivo é da versão {version} do banco; esta versão do app lê até a {latest}"
            ).format(version=version, latest=migrations.latest_version())
        )
    found = _schema(conn)
    expected, indexes = _expected_schema(version)
    unknown_indexes = _indexes(conn) - indexes
    if unknown_indexes:
        raise InvalidExportError(
            tr("índices desconhecidos no arquivo: {names}").format(names=sorted(unknown_indexes))
        )
    expected |= extra
    if set(found) != set(expected):
        more = sorted(set(found) - set(expected))
        missing = sorted(set(expected) - set(found))
        raise InvalidExportError(
            tr("tabelas diferentes das do ISP Bench (a mais: {more}, faltando: {missing})").format(
                more=more, missing=missing
            )
        )
    for table, columns in expected.items():
        if found[table] != columns:
            raise InvalidExportError(f"a tabela {table} tem colunas diferentes das esperadas")


def _validate(conn: sqlite3.Connection) -> dict[str, str]:
    # NOT NULL is explicit on the key: SQLite versions disagree on whether a STRICT text primary
    # key reports it.
    check_schema(conn, {"export_meta": [("key", "TEXT", 1, 1), ("value", "TEXT", 1, 0)]})
    meta = {row[0]: row[1] for row in conn.execute("SELECT key, value FROM export_meta")}
    if meta.get("format_version") != str(FORMAT_VERSION):
        raise InvalidExportError(
            tr("formato {found!r}; esta versão do app lê o {ours}").format(
                found=meta.get("format_version"), ours=FORMAT_VERSION
            )
        )
    return meta


@dataclass(slots=True)
class ExportContents:
    meta: dict[str, str]
    scenarios: list[Scenario]
    campaigns: list[Campaign]
    bundles: list[RunBundle]
    plans: list[FloorPlan] = field(default_factory=list)
    spans: list[WatchSpan] = field(default_factory=list)
    outages: list[Outage] = field(default_factory=list)
    events: list[Milestone] = field(default_factory=list)
    drops: list[PortDrop] = field(default_factory=list)


def bring_up_to_date(path: Path) -> None:
    """Migrate a file of an older app. Only after ``_validate``: by then its tables are exactly
    the ones this app created in that version."""
    conn = sqlite3.connect(path, autocommit=True)
    try:
        conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        conn.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
        migrations.migrate(conn, backup_dir=None)
    finally:
        conn.close()


def read_file(path: Path) -> ExportContents:
    """Read and validate a ``.ispbench`` without touching the user's database."""
    path = Path(path)
    size = path.stat().st_size
    if size > MAX_BYTES:
        raise InvalidExportError(tr("o arquivo passa de 2 GB"))
    with path.open("rb") as handle:
        if handle.read(len(SQLITE_HEADER)) != SQLITE_HEADER:
            raise InvalidExportError(tr("não é um arquivo .ispbench"))
    with tempfile.TemporaryDirectory(prefix="ispbench-import-") as folder:
        copy = Path(folder) / "received.ispbench"
        shutil.copyfile(path, copy)
        conn = open_untrusted(copy)
        try:
            try:
                meta = _validate(conn)
                if migrations.user_version(conn) < migrations.latest_version():
                    conn.close()
                    bring_up_to_date(copy)
                    conn = open_untrusted(copy)
                scenarios = ScenarioRepository(conn).list(include_archived=True)
                # Another computer's schedule: known here, never started here.
                campaigns = [
                    dataclasses.replace(c, active=False) for c in CampaignRepository(conn).list()
                ]
                plans = FloorPlanRepository(conn).list()
                watched = OutageRepository(conn)
                spans = [span for s in scenarios for span in watched.spans(s.id)]
                # One without an end would be taken for an outage of this computer, going on now.
                outages = [
                    o for s in scenarios for o in watched.list(s.id) if o.ended_at is not None
                ]
                ports = PortRepository(conn)
                drops = [d for s in scenarios for d in ports.list(s.id) if d.ended_at is not None]
                events = MilestoneRepository(conn).list()
                runs_repo = RunRepository(conn)
                bundles = []
                for scenario in scenarios:
                    runs = runs_repo.select(scenario_id=scenario.id, newest_first=False)
                    bundles += runs_repo.bundles([r.id for r in runs], samples=True)
                orphans = conn.execute(
                    "SELECT count(*) FROM run WHERE scenario_id NOT IN (SELECT id FROM scenario)"
                ).fetchone()[0]
            except sqlite3.DatabaseError as exc:
                raise InvalidExportError(
                    tr("não foi possível ler o arquivo: {exc}").format(exc=exc)
                ) from exc
            except (ValueError, KeyError, TypeError) as exc:
                raise InvalidExportError(
                    tr("dados inválidos no arquivo: {exc}").format(exc=exc)
                ) from exc
        finally:
            conn.close()
    if orphans:
        raise InvalidExportError(tr("há medições sem cenário no arquivo"))
    if any(b.run.computer_id is not None and b.computer is None for b in bundles):
        raise InvalidExportError(tr("há medições de um computador que não está no arquivo"))
    if {c.scenario_id for c in campaigns} - {s.id for s in scenarios}:
        raise InvalidExportError(tr("há campanhas sem cenário no arquivo"))
    if {e.scenario_id for e in events} - {None} - {s.id for s in scenarios}:
        raise InvalidExportError(tr("há eventos sem cenário no arquivo"))
    if {s.plan_id for s in scenarios if s.plan_id} - {p.id for p in plans}:
        raise InvalidExportError(tr("há cenários de uma planta que não está no arquivo"))
    return ExportContents(meta, scenarios, campaigns, bundles, plans, spans, outages, events, drops)


def _bring_observations(db: Database, contents: ExportContents) -> None:
    """The outages and the events, without touching the ones already here."""
    known = {event.id for event in db.milestones.list()}
    for event in contents.events:
        if event.id not in known:
            db.milestones.insert(event)
    for scenario in contents.scenarios:
        spans = {span.id for span in db.outages.spans(scenario.id)}
        falls = {outage.id for outage in db.outages.list(scenario.id)}
        for span in contents.spans:
            if span.scenario_id == scenario.id and span.id not in spans:
                db.outages.insert_span(span)
        for outage in contents.outages:
            if outage.scenario_id == scenario.id and outage.id not in falls:
                db.outages.insert(outage)
    for drop in contents.drops:
        if db.scenarios.get(drop.scenario_id) is not None:
            db.ports.insert(drop)


def import_file(db: Database, path: Path, *, dry_run: bool = False) -> ImportReport:
    contents = read_file(path)
    meta, scenarios, bundles = contents.meta, contents.scenarios, contents.bundles
    report = ImportReport(
        path=Path(path),
        format_version=int(meta.get("format_version", "0")),
        exported_at=meta.get("exported_at"),
        app_version=meta.get("app_version"),
    )
    new_scenarios = []
    for scenario in scenarios:
        if db.scenarios.get(scenario.id) is None:
            new_scenarios.append(scenario)
            report.scenarios_added.append(scenario.title)
        else:
            report.scenarios_existing.append(scenario.title)
    new_runs = [b for b in bundles if not db.runs.exists(b.run.id)]
    report.runs_added = len(new_runs)
    report.runs_existing = len(bundles) - len(new_runs)
    if dry_run:
        return report
    with transaction(db.conn):
        wanted = {s.plan_id for s in new_scenarios}
        for plan in contents.plans:
            if plan.id in wanted and db.plans.get(plan.id) is None:
                db.plans.insert(plan)
        for scenario in new_scenarios:
            db.scenarios.insert(scenario)
        for campaign in contents.campaigns:
            if db.campaigns.get(campaign.id) is None:
                db.campaigns.insert(campaign)
        _bring_observations(db, contents)
        for bundle in new_runs:
            campaign_id = bundle.run.campaign_id
            if campaign_id is not None and db.campaigns.get(campaign_id) is None:
                run = dataclasses.replace(bundle.run, campaign_id=None)
                bundle = dataclasses.replace(bundle, run=run)
            db.runs.insert(bundle)
        for scenario in scenarios:
            db.runs.mark_ports(scenario.id)
    return report
