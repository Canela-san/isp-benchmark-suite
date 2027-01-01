"""``ispbench doctor``: is this computer ready to measure?

Each check says what it found in plain Portuguese and, when something is missing, what to do.
Nothing here needs administrator rights, nothing goes to the network, and nothing is changed.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from ispbench import __version__, paths
from ispbench.i18n import N_, tr
from ispbench.storage import migrations
from ispbench.storage.database import MIN_SQLITE


class Level(StrEnum):
    OK = "ok"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Check:
    id: str
    title: str
    level: Level
    detail: str
    hint: str = ""


@dataclass(frozen=True, slots=True)
class Report:
    version: str
    python: str
    system: str
    install: str
    checks: tuple[Check, ...]

    @property
    def ok(self) -> bool:
        """Warnings limit what can be measured; only errors stop the app from working."""
        return all(c.level is not Level.ERROR for c in self.checks)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["ok"] = self.ok
        return data


# --- how the app was installed ------------------------------------------------------------------


def _msix_package() -> str | None:
    """The MSIX package full name when running packaged (Windows), else None."""
    if sys.platform == "win32":
        length = ctypes.c_uint32(0)
        kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined,unused-ignore]
        error = kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
        if error == 15700:  # APPMODEL_ERROR_NO_PACKAGE
            return None
        buffer = ctypes.create_unicode_buffer(length.value)
        if kernel32.GetCurrentPackageFullName(ctypes.byref(length), buffer) == 0:
            return str(buffer.value)
    return None


def install_kind() -> str:
    """msix | deb | setup | bundle | python: where updates come from depends on it. ``setup`` is
    the Windows installer (packaging/windows/setup.py), which leaves its uninstaller beside us."""
    if _msix_package():
        return "msix"
    if getattr(sys, "frozen", False):
        here = Path(sys.executable).resolve()
        if here.is_relative_to("/opt/ispbench"):
            return "deb"
        return "setup" if (here.parent / "unins000.exe").is_file() else "bundle"
    return "python"


# --- checks ---------------------------------------------------------------------------------------


def check_data_dir() -> Check:
    folder = paths.data_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".doctor-", delete=True):
            pass
    except OSError as exc:
        return Check(
            "data_dir",
            tr("Pasta de dados"),
            Level.ERROR,
            tr("não dá para gravar em {folder}: {reason}").format(
                folder=folder, reason=exc.strerror or exc
            ),
            tr("Verifique as permissões da pasta ou defina outra em ISPBENCH_DATA_DIR."),
        )
    return Check("data_dir", tr("Pasta de dados"), Level.OK, str(folder))


def check_sqlite() -> Check:
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        wanted = ".".join(map(str, MIN_SQLITE))
        return Check(
            "sqlite",
            tr("Banco de dados (SQLite)"),
            Level.ERROR,
            tr("versão {sqlite_version}; é preciso a {wanted} ou mais nova").format(
                sqlite_version=sqlite3.sqlite_version, wanted=wanted
            ),
            tr("Atualize o sistema ou use o pacote do ISP Bench, que traz o próprio SQLite."),
        )
    return Check(
        "sqlite",
        tr("Banco de dados (SQLite)"),
        Level.OK,
        tr("versão {sqlite_version}").format(sqlite_version=sqlite3.sqlite_version),
    )


def check_database() -> Check:
    db = paths.database_path()
    if not db.exists():
        return Check(
            "database",
            tr("Suas medições"),
            Level.INFO,
            tr("ainda não há banco; ele é criado na primeira medição ou importação"),
        )
    try:
        conn = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
        try:
            version = migrations.user_version(conn)
            runs = conn.execute("SELECT count(*) FROM run").fetchone()[0] if version else 0
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return Check(
            "database",
            tr("Suas medições"),
            Level.ERROR,
            tr("não foi possível ler {db}: {exc}").format(db=db, exc=exc),
            tr("Feche outros programas que estejam usando o arquivo e tente de novo."),
        )
    latest = migrations.latest_version()
    if version > latest:
        return Check(
            "database",
            tr("Suas medições"),
            Level.ERROR,
            tr(
                "o banco é da versão {version} do esquema, mais nova que a deste app ({latest})"
            ).format(version=version, latest=latest),
            tr("Atualize o ISP Bench."),
        )
    if 0 < version < migrations.BASE:
        return Check(
            "database",
            tr("Suas medições"),
            Level.ERROR,
            tr("o banco é de uma versão do app anterior à 0.9"),
            str(migrations.SchemaTooOldError(version)),
        )
    detail = tr("{runs} medições em {db} (esquema {version})").format(
        runs=runs, db=db, version=version
    )
    if version < latest:
        detail += tr("; será atualizado para o esquema {latest}, com backup antes").format(
            latest=latest
        )
    return Check("database", tr("Suas medições"), Level.OK, detail)


_ICMP = N_("Ping sem administrador (ICMP)")
_WIFI = N_("Dados do Wi-Fi")
_ROUTE = N_("Rota até os servidores")
_SCHEDULER = N_("Agendamento de medições")


def _run_quiet(*argv: str) -> int | None:
    try:
        return subprocess.run(argv, capture_output=True, timeout=10, check=False).returncode
    except OSError, subprocess.TimeoutExpired:
        return None


# Each system gets its own definition: mypy checks the one of the platform it targets
# (CI runs it for Linux and for Windows).
if sys.platform == "win32":

    def check_icmp() -> Check:
        try:
            ctypes.WinDLL("iphlpapi").IcmpCreateFile  # noqa: B018
        except OSError, AttributeError:
            return Check("icmp", tr(_ICMP), Level.ERROR, tr("IcmpSendEcho indisponível no Windows"))
        return Check("icmp", tr(_ICMP), Level.OK, tr("IcmpSendEcho2 do Windows"))

    def check_wifi() -> Check:
        try:
            ctypes.WinDLL("wlanapi")
        except OSError:
            return Check(
                "wifi",
                tr(_WIFI),
                Level.INFO,
                tr("sem o serviço de Wi-Fi (computador só com cabo?)"),
            )
        return Check(
            "wifi",
            tr(_WIFI),
            Level.OK,
            tr("WlanAPI do Windows"),
            tr(
                "No Windows 11 24H2 ou mais novo, ler banda e sinal pede a permissão de "
                "Localização."
            ),
        )

    def check_route_tools() -> Check:
        return Check(
            "route", tr(_ROUTE), Level.OK, tr("feita pelo próprio app (IcmpSendEcho2 com TTL)")
        )

    def check_scheduler() -> Check:
        system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
        if (Path(system_root) / "System32" / "schtasks.exe").exists():
            return Check(
                "scheduler", tr(_SCHEDULER), Level.OK, tr("Agendador de Tarefas do Windows")
            )
        return Check(
            "scheduler", tr(_SCHEDULER), Level.WARNING, tr("Agendador de Tarefas não encontrado")
        )

else:

    def _ping_group_range() -> tuple[int, int] | None:
        try:
            low, high = Path("/proc/sys/net/ipv4/ping_group_range").read_text().split()
            return int(low), int(high)
        except OSError, ValueError:
            return None

    def check_icmp() -> Check:
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
        except PermissionError:
            detail = tr("o sistema não deixa programas comuns enviarem ping")
            allowed = _ping_group_range()
            if allowed:
                detail += f" (net.ipv4.ping_group_range = {allowed[0]} {allowed[1]})"
            return Check(
                "icmp",
                tr(_ICMP),
                Level.WARNING,
                detail,
                tr(
                    "Libere com: sudo sysctl -w net.ipv4.ping_group_range='0 2147483647'. Sem "
                    "isso, as medições usam conexões TCP, que funcionam com menos alvos."
                ),
            )
        except OSError as exc:
            return Check(
                "icmp",
                tr(_ICMP),
                Level.WARNING,
                tr("socket ICMP indisponível: {exc}").format(exc=exc),
            )
        probe.close()
        return Check("icmp", tr(_ICMP), Level.OK, tr("sockets ICMP sem privilégio"))

    def check_wifi() -> Check:
        found = [tool for tool in ("iw", "nmcli") if shutil.which(tool)]
        if "iw" in found:
            return Check(
                "wifi",
                tr(_WIFI),
                Level.OK,
                tr("ferramentas encontradas: {names}").format(names=", ".join(found)),
            )
        return Check(
            "wifi",
            tr(_WIFI),
            Level.WARNING,
            tr("o programa iw não está instalado: banda, canal e sinal do Wi-Fi ficariam de fora"),
            tr("Instale com: sudo apt install iw"),
        )

    def check_route_tools() -> Check:
        found = [tool for tool in ("mtr", "tracepath") if shutil.which(tool)]
        if found:
            return Check(
                "route",
                tr(_ROUTE),
                Level.OK,
                tr("ferramentas encontradas: {names}").format(names=", ".join(found)),
            )
        return Check(
            "route",
            tr(_ROUTE),
            Level.WARNING,
            tr("nem mtr nem tracepath estão instalados"),
            tr("Instale com: sudo apt install mtr-tiny"),
        )

    def check_scheduler() -> Check:
        if not shutil.which("systemctl"):
            return Check(
                "scheduler",
                tr(_SCHEDULER),
                Level.WARNING,
                tr("sem systemd: campanhas agendadas não funcionam"),
            )
        if _run_quiet("systemctl", "--user", "show-environment") == 0:
            return Check("scheduler", tr(_SCHEDULER), Level.OK, tr("timers do systemd do usuário"))
        return Check(
            "scheduler",
            tr(_SCHEDULER),
            Level.WARNING,
            tr("o systemd do usuário não respondeu (sessão sem login gráfico ou contêiner?)"),
            tr("Campanhas agendadas precisam de uma sessão de usuário normal."),
        )


CHECKS: tuple[Callable[[], Check], ...] = (
    check_data_dir,
    check_sqlite,
    check_database,
    check_icmp,
    check_wifi,
    check_route_tools,
    check_scheduler,
)


def run_checks() -> Report:
    results = []
    for check in CHECKS:
        try:
            results.append(check())
        except Exception as exc:  # a broken check must not hide the others
            results.append(
                Check(check.__name__.removeprefix("check_"), check.__name__, Level.ERROR, repr(exc))
            )
    return Report(
        version=__version__,
        python=platform.python_version(),
        system=f"{platform.system()} {platform.release()} ({platform.machine()})",
        install=install_kind(),
        checks=tuple(results),
    )
