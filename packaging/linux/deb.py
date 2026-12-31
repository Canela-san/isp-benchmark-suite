"""The ``.deb`` package: the PyInstaller folder (packaging/build.sh) installed by apt.

    python3 packaging/linux/deb.py APP_FOLDER OUTDIR [--version X]

writes ``OUTDIR/ispbench_<version>_amd64.deb``.

What it installs:

- ``/opt/ispbench/``: the app (the whole PyInstaller folder);
- ``/usr/bin/ispbench`` and ``/usr/bin/ispbench-gui``: small scripts that run the executables;
- the completion of the commands for bash, zsh and fish;
- the menu entry, the icon (``hicolor``) and the AppStream page, named after the app id, which is
  also the Wayland app_id of the window (the right icon in the task bar);
- the key and the source of the APT repository (``/usr/share/keyrings``,
  ``/etc/apt/sources.list.d``): whoever installs a downloaded ``.deb`` also gets new versions
  from the system updater. They are the same files the install commands download, so adding the
  repository first asks nothing.

Menu, icon and AppStream caches are refreshed by dpkg triggers: the package has no maintainer
scripts. The dependencies are the system libraries the package does not carry: OpenGL, X11, xcb,
Wayland, fontconfig, GLib and libstdc++ (``packaging/pyinstaller/trim.py`` says why). The CI checks
them by installing the package in clean containers and running ``ldd`` on every library in it.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]

PACKAGE = "ispbench"
APP_ID = "io.github.canela_san.ISPBench"
INSTALL_DIR = PurePosixPath("/opt/ispbench")
EXECUTABLES = ("ispbench", "ispbench-gui")
PROJECT_URL = "https://github.com/Canela-san/isp-benchmark-suite"
REPO_URL = "https://canela-san.github.io/isp-benchmark-suite"
"""The APT repository (the project's GitHub Pages, published by .github/workflows/apt.yml)."""
PUBLIC_KEY = ROOT / "packaging" / "linux" / "apt" / "ispbench.asc"
KEYRING_FILE = PurePosixPath("/usr/share/keyrings/ispbench.gpg")
SOURCES_FILE = PurePosixPath("/etc/apt/sources.list.d/ispbench.sources")

SYSCTL_FILE = PurePosixPath("/usr/lib/sysctl.d/60-ispbench-ping.conf")
"""A name in ``/etc/sysctl.d`` equal to this one, or any later one, wins over it."""

DEPENDS = (
    "libc6 (>= 2.35)",
    # what the package takes from the system on purpose (packaging/pyinstaller/trim.py)
    "libstdc++6",
    "libgcc-s1",
    "libgl1",
    "libegl1",
    "libgbm1",
    "libdrm2",
    "libfontconfig1",
    "libfreetype6",
    "libglib2.0-0t64 | libglib2.0-0",
    "libdbus-1-3",
    # X11 and xcb: what Qt's platform plugin needs
    "libx11-6",
    "libx11-xcb1",
    "libxext6",
    "libxfixes3",
    "libxrender1",
    "libxcb1",
    "libxcb-glx0",
    "libxcb-randr0",
    "libxcb-render0",
    "libxcb-shm0",
    "libxcb-sync1",
    "libxcb-xfixes0",
    "libxcb-cursor0",
    "libxcb-icccm4",
    "libxcb-image0",
    "libxcb-keysyms1",
    "libxcb-render-util0",
    "libxcb-shape0",
    "libxcb-xkb1",
    "libxkbcommon0",
    "libxkbcommon-x11-0",
    # Wayland
    "libwayland-client0",
    "libwayland-cursor0",
    "libwayland-egl1",
)
RECOMMENDS = ("iw", "mtr-tiny", "fonts-dejavu-core")
"""iw: band, channel and signal of the Wi-Fi; mtr-tiny: routes; fonts: a system without any."""
SUGGESTS = ("iperf3",)

SUMMARY = "Mede a qualidade da internet e compara conexões"
SCREENSHOTS = (
    ("home", "A última medição e o botão para testar agora"),
    ("map", "O mapa do Wi-Fi da casa"),
    ("isps", "Cinco notas para cada operadora"),
    ("analysis", "A internet ao longo do dia"),
)
"""For the software centers: pictures of ``assets/screens/``, which the site serves."""
DESCRIPTION = """\
Mede a qualidade da internet ao longo do tempo e compara conexões
 O ISP Bench mede latência, jitter, perda de pacotes, quedas e velocidade,
 com e sem carga, e guarda cada medição dentro de um cenário com título e
 descrição: a operadora, o plano, o meio (cabo, Wi-Fi 5, Wi-Fi 6E...) e o
 roteador. Depois compara cenários com estatística honesta, dizendo quando
 ainda há poucos dados, e desenha um mapa de onde o Wi-Fi é bom em casa.
 Os dados ficam no computador, sem telemetria."""


def version_from_source(root: Path = ROOT) -> str:
    """The version in ``src/ispbench/__init__.py``; between tags, with what came after it
    (``0.1.0+git3.gabc1234``), which apt sorts after the version and before the next one."""
    text = (root / "src" / "ispbench" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r'^__version__ = "([^"]+)"', text, re.MULTILINE)
    if found is None:
        raise SystemExit("no __version__ in src/ispbench/__init__.py")
    version = found[1]
    described = subprocess.run(
        ["git", "-C", str(root), "describe", "--tags", "--long", "--match", "v*"],
        capture_output=True,
        text=True,
        check=False,  # no tag (shallow clone): the version stays the source one
    ).stdout.strip()
    match = re.fullmatch(r"v(.+)-(\d+)-g([0-9a-f]+)", described)
    if match is None or (match[2] == "0" and match[1] == version):
        return version
    return f"{version}+git{match[2]}.g{match[3]}"


def control(version: str, size_kib: int) -> str:
    return "\n".join(
        [
            f"Package: {PACKAGE}",
            f"Version: {version}",
            "Architecture: amd64",
            f"Maintainer: Canela-san <{PROJECT_URL}/issues>",
            f"Installed-Size: {size_kib}",
            f"Depends: {', '.join(DEPENDS)}",
            f"Recommends: {', '.join(RECOMMENDS)}",
            f"Suggests: {', '.join(SUGGESTS)}",
            "Section: net",
            "Priority: optional",
            f"Homepage: {PROJECT_URL}",
            f"Description: {DESCRIPTION}",
            "",
        ]
    )


def launcher(executable: str) -> str:
    """A script, not a symlink: PyInstaller finds its folder from the real path of the binary."""
    return f'#!/bin/sh\nexec {INSTALL_DIR / executable} "$@"\n'


def apt_source() -> str:
    """The repository in deb822 format (apt 2.x)."""
    return "\n".join(
        [
            "Types: deb",
            f"URIs: {REPO_URL}",
            "Suites: stable",
            "Components: main",
            "Architectures: amd64",
            f"Signed-By: {KEYRING_FILE}",
            "",
        ]
    )


def ping_setting() -> str:
    """Debian and Fedora ship this setting; Ubuntu and what is based on it do not, and there the
    app could not ping nor trace the route (docs/adr/0010-icmp-proprio.md)."""
    return (
        "# ISP Bench: lets programs without administrator rights send ping (ICMP echo and nothing\n"
        "# else). The same line is the default on Debian 13 and Fedora. To keep it closed, create\n"
        f"# /etc/sysctl.d/{SYSCTL_FILE.name} with your own value.\n"
        "net.ipv4.ping_group_range = 0 2147483647\n"
    )


def postinst() -> str:
    """Applies the setting now, not only at the next boot. ``systemd-sysctl`` reads every folder
    in order, so a choice of the administrator still wins."""
    return """#!/bin/sh
set -e
if [ "$1" = configure ] && [ -d /run/systemd/system ]; then
    /usr/lib/systemd/systemd-sysctl --prefix=/net/ipv4/ping_group_range || true
fi
"""


def desktop_entry() -> str:
    return "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            "Name=ISP Bench",
            "GenericName=Medidor de qualidade da internet",
            "GenericName[en]=Internet quality meter",
            f"Comment={SUMMARY}",
            "Comment[en]=Measures your internet quality over time and compares connections",
            "Exec=/usr/bin/ispbench-gui",
            f"Icon={APP_ID}",
            "Terminal=false",
            "Categories=Network;Monitor;Qt;",
            "Keywords=internet;wifi;velocidade;latência;ping;operadora;speed;latency;isp;",
            f"StartupWMClass={APP_ID}",
            "StartupNotify=true",
            "",
        ]
    )


def metainfo(version: str, date: dt.date) -> str:
    body = " ".join(line.strip() for line in DESCRIPTION.splitlines()[1:])
    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<component type="desktop-application">',
            f"  <id>{APP_ID}</id>",
            "  <metadata_license>CC0-1.0</metadata_license>",
            "  <project_license>MIT</project_license>",
            "  <name>ISP Bench</name>",
            f"  <summary>{escape(SUMMARY)}</summary>",
            f"  <description><p>{escape(body)}</p></description>",
            f'  <launchable type="desktop-id">{APP_ID}.desktop</launchable>',
            f'  <url type="homepage">{PROJECT_URL}</url>',
            f'  <url type="bugtracker">{PROJECT_URL}/issues</url>',
            "  <provides>",
            f"    <binary>{EXECUTABLES[0]}</binary>",
            f"    <binary>{EXECUTABLES[1]}</binary>",
            "  </provides>",
            "  <categories><category>Network</category><category>Monitor</category></categories>",
            "  <screenshots>",
            *(
                f"    <screenshot{' type="default"' if number == 0 else ''}>"
                f"<caption>{escape(caption)}</caption>"
                f"<image>{REPO_URL}/screens/{name}-light.webp</image></screenshot>"
                for number, (name, caption) in enumerate(SCREENSHOTS)
            ),
            "  </screenshots>",
            '  <content_rating type="oars-1.1"/>',
            f'  <releases><release version="{version.split("+")[0]}" date="{date.isoformat()}"/>'
            "</releases>",
            "</component>",
            "",
        ]
    )


def copyright_file() -> str:
    """Debian's machine-readable copyright format (DEP-5)."""
    return "\n".join(
        [
            "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/",
            "Upstream-Name: ISP Bench",
            f"Source: {PROJECT_URL}",
            "",
            "Files: *",
            "Copyright: 2026 Canela-san",
            "License: MIT",
            f" The full text is in {INSTALL_DIR}/_internal/LICENSE. The bundled libraries",
            " (Python, Qt/PySide6 under the LGPL-3.0, Typer, platformdirs and others) keep",
            " their own licenses.",
            "",
            "Files: _internal/ispbench/data/fonts/*",
            "Copyright: 2022 The Instrument Sans Project Authors",
            "License: OFL-1.1",
            f" The full text is in {INSTALL_DIR}/_internal/ispbench/data/fonts/OFL.txt.",
            "",
            "Files: _internal/ispbench/gui/resources/icons/*",
            "Copyright: 2026 Lucide Icons and Contributors",
            "License: ISC",
            f" The full text is in {INSTALL_DIR}/_internal/ispbench/gui/resources/icons/LICENSE.",
            "",
        ]
    )


def keyring(asc: Path = PUBLIC_KEY) -> bytes | None:
    """The repository's public key in the binary form ``Signed-By`` reads, or None without it."""
    if not asc.is_file():
        return None
    return subprocess.run(
        ["gpg", "--dearmor"], input=asc.read_bytes(), capture_output=True, check=True
    ).stdout


def _write(path: Path, content: str | bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8")
    else:
        path.write_bytes(content)
    path.chmod(mode)


def completions(app_folder: Path) -> dict[PurePosixPath, bytes]:
    """What the shells need to complete the commands with Tab, written by the program itself."""
    places = {
        "bash": PurePosixPath("/usr/share/bash-completion/completions/ispbench"),
        "zsh": PurePosixPath("/usr/share/zsh/vendor-completions/_ispbench"),
        "fish": PurePosixPath("/usr/share/fish/vendor_completions.d/ispbench.fish"),
    }
    with tempfile.TemporaryDirectory() as nowhere:  # not the choices of who builds it
        env = {**os.environ, "ISPBENCH_DATA_DIR": nowhere, "LC_ALL": "pt_BR.UTF-8"}
        return {
            path: subprocess.run(
                [app_folder / "ispbench", "completion", shell],
                capture_output=True, check=True, env=env, timeout=120,
            ).stdout
            for shell, path in places.items()
        }  # fmt: skip


def assemble(app_folder: Path, root: Path, version: str, key: bytes | None) -> None:
    """The package tree in ``root`` (what ``dpkg-deb --build`` packs)."""
    shutil.copytree(app_folder, root / INSTALL_DIR.relative_to("/"), symlinks=True)
    shutil.copy2(ROOT / "LICENSE", root / INSTALL_DIR.relative_to("/") / "_internal" / "LICENSE")
    for executable in EXECUTABLES:
        _write(root / "usr/bin" / executable, launcher(executable), 0o755)
    _write(root / "usr/share/applications" / f"{APP_ID}.desktop", desktop_entry())
    manual = (ROOT / "packaging" / "linux" / "ispbench.1").read_bytes()
    for name in EXECUTABLES:
        _write(root / "usr/share/man/man1" / f"{name}.1.gz", gzip.compress(manual, 9, mtime=0))
    for path, script in completions(app_folder).items():
        _write(root / path.relative_to("/"), script)
    _write(
        root / "usr/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg",
        (ROOT / "src/ispbench/gui/resources/icon.svg").read_bytes(),
    )
    _write(
        root / "usr/share/metainfo" / f"{APP_ID}.metainfo.xml", metainfo(version, _release_date())
    )
    _write(root / "usr/share/doc" / PACKAGE / "copyright", copyright_file())
    changelog = (ROOT / "CHANGELOG.md").read_bytes()
    _write(root / "usr/share/doc" / PACKAGE / "changelog.gz", gzip.compress(changelog, 9, mtime=0))
    conffiles = []
    if key is not None:
        _write(root / KEYRING_FILE.relative_to("/"), key)
        _write(root / SOURCES_FILE.relative_to("/"), apt_source())
        conffiles.append(str(SOURCES_FILE))
    size = sum(p.lstat().st_size for p in root.rglob("*") if not p.is_dir()) // 1024
    _write(root / "DEBIAN" / "control", control(version, size))
    if conffiles:
        _write(root / "DEBIAN" / "conffiles", "\n".join(conffiles) + "\n")
    _write(root / SYSCTL_FILE.relative_to("/"), ping_setting())
    _write(root / "DEBIAN" / "postinst", postinst())
    # Owned by root, nobody else writes. Only folders and the programs run directly are
    # executable: the libraries come from the wheels with the bit set, and need none.
    programs = {root / INSTALL_DIR.relative_to("/") / e for e in EXECUTABLES}
    programs |= {root / "usr/bin" / e for e in EXECUTABLES}
    programs.add(root / "DEBIAN" / "postinst")
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or path in programs else 0o644)


def build(
    app_folder: Path, outdir: Path, version: str | None = None, *, fast: bool = False
) -> Path:
    """``fast``: light compression, for a package that is only installed in a test."""
    if not (app_folder / EXECUTABLES[0]).is_file():
        raise SystemExit(f"{app_folder} is not the PyInstaller folder (no {EXECUTABLES[0]})")
    version = version or version_from_source()
    outdir.mkdir(parents=True, exist_ok=True)
    deb = outdir / f"{PACKAGE}_{version}_amd64.deb"
    with tempfile.TemporaryDirectory(prefix="deb-", dir=outdir) as temp:
        root = Path(temp) / "root"
        root.mkdir()
        assemble(app_folder, root, version, keyring())
        subprocess.run(
            [
                "dpkg-deb",
                "--root-owner-group",
                *(["-Zgzip", "-z1"] if fast else ["-Zxz", "-z6"]),
                "--build",
                str(root),
                str(deb),
            ],
            check=True,
            env={**os.environ, "SOURCE_DATE_EPOCH": _commit_time()},
        )
    return deb


def _release_date() -> dt.date:
    """The day of the last commit (the package is reproducible), or today outside Git."""
    utc = dt.timezone.utc  # noqa: UP017 (runs on the build host's python3, 3.10 on Ubuntu 22.04)
    stamp = int(_commit_time()) or dt.datetime.now(utc).timestamp()
    return dt.datetime.fromtimestamp(stamp, utc).date()


def _commit_time() -> str:
    found = subprocess.run(
        ["git", "-C", str(ROOT), "log", "-1", "--format=%ct"],
        capture_output=True,
        text=True,
        check=False,
    )
    return found.stdout.strip() or "0"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Builds the ISP Bench .deb from the PyInstaller folder."
    )
    parser.add_argument("app_folder", type=Path, help="OUTDIR/dist/ispbench of packaging/build.sh")
    parser.add_argument("outdir", type=Path)
    parser.add_argument(
        "--version", help="package version (default: the source one + git describe)"
    )
    parser.add_argument("--fast", action="store_true", help="light compression, only for tests")
    args = parser.parse_args(argv)
    deb = build(args.app_folder.resolve(), args.outdir.resolve(), args.version, fast=args.fast)
    sys.stdout.write(f"{deb}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
