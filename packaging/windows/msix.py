"""The Microsoft Store MSIX package: the same PyInstaller folder, plus the manifest and the icons.

    python packaging/windows/msix.py APP_FOLDER OUTDIR --version 0.1.0 --makeappx PATH
    python packaging/windows/msix.py APP_FOLDER OUTDIR --version 0.1.0 --folder-only

Two applications in one package:

- ``ISPBench`` (``ispbench-gui.exe``): the desktop app, in the Start menu;
- ``ISPBenchCLI`` (``ispbench.exe``): the command line, hidden from the Start menu and reachable
  through its execution alias, ``ispbench.exe``. The Task Scheduler and the terminal use it.

**The identity** (package name, publisher ``CN=`` and display name) comes from Partner Center
(the app → Product identity), through ``ISPBENCH_STORE_NAME``, ``ISPBENCH_STORE_PUBLISHER`` and
``ISPBENCH_STORE_PUBLISHER_DISPLAY``. Without them the test identity is used, which the CI signs
with a throwaway certificate to install and run the package. The Store package goes unsigned:
Microsoft signs it. Steps for the Store: packaging/windows/STORE.md.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))

GUI_EXE = "ispbench-gui.exe"
CLI_EXE = "ispbench.exe"
DISPLAY_NAME = "ISP Bench"
DESCRIPTION = "Mede a qualidade da sua internet ao longo do tempo e compara conexões"
ICONS = {  # manifest name: (side in pixels at 100 %, scales)
    "Square44x44Logo": (44, (100, 200, 400)),
    "Square150x150Logo": (150, (100, 200, 400)),
    "StoreLogo": (50, (100, 200, 400)),
}
UNPLATED_SIDES = (16, 24, 32, 48, 256)
"""Task bar and Explorer icons without the tile background (``targetsize-N_altform-unplated``)."""


@dataclass(frozen=True)
class Identity:
    """What Microsoft assigns to the app in Partner Center."""

    name: str = "ISPBench.Test"
    publisher: str = "CN=ISP Bench Test"
    publisher_display: str = "ISP Bench"

    @classmethod
    def from_environment(cls) -> Identity:
        names = (
            "ISPBENCH_STORE_NAME",
            "ISPBENCH_STORE_PUBLISHER",
            "ISPBENCH_STORE_PUBLISHER_DISPLAY",
        )
        values = [os.environ.get(n, "").strip() for n in names]
        if not any(values):
            return cls()
        if not all(values):
            raise SystemExit(f"the Store identity needs all three variables: {', '.join(names)}")
        return cls(*values)


def four_part_version(version: str) -> str:
    """``0.1.0`` → ``0.1.0.0``: the Store wants four numbers and keeps the last one for itself."""
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    if match is None:
        raise SystemExit(f"version {version!r} is not X.Y.Z")
    return ".".join(match.groups()) + ".0"


def manifest(version: str, identity: Identity) -> str:
    a = quoteattr
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
         xmlns:uap5="http://schemas.microsoft.com/appx/manifest/uap/windows10/5"
         xmlns:desktop4="http://schemas.microsoft.com/appx/manifest/desktop/windows10/4"
         xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
         IgnorableNamespaces="uap uap5 desktop4 rescap">
  <Identity Name={a(identity.name)} Publisher={a(identity.publisher)}
            Version={a(four_part_version(version))} ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>{DISPLAY_NAME}</DisplayName>
    <PublisherDisplayName>{escape(identity.publisher_display)}</PublisherDisplayName>
    <Description>{escape(DESCRIPTION)}</Description>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>
  <Resources>
    <Resource Language="pt-BR" />
    <Resource Language="en-US" />
  </Resources>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0"
                        MaxVersionTested="10.0.26100.0" />
  </Dependencies>
  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
  <Applications>
    <Application Id="ISPBench" Executable="{GUI_EXE}" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="{DISPLAY_NAME}" Description={a(DESCRIPTION)}
                          BackgroundColor="transparent"
                          Square150x150Logo="Assets\\Square150x150Logo.png"
                          Square44x44Logo="Assets\\Square44x44Logo.png" />
      <Extensions>
        <uap5:Extension Category="windows.appExecutionAlias" Executable="{GUI_EXE}"
                        EntryPoint="Windows.FullTrustApplication">
          <uap5:AppExecutionAlias>
            <uap5:ExecutionAlias Alias="{GUI_EXE}" />
          </uap5:AppExecutionAlias>
        </uap5:Extension>
      </Extensions>
    </Application>
    <Application Id="ISPBenchCLI" Executable="{CLI_EXE}" EntryPoint="Windows.FullTrustApplication"
                 desktop4:Subsystem="console" desktop4:SupportsMultipleInstances="true">
      <uap:VisualElements DisplayName="{DISPLAY_NAME} (linha de comando)"
                          Description={a(DESCRIPTION)}
                          BackgroundColor="transparent"
                          Square150x150Logo="Assets\\Square150x150Logo.png"
                          Square44x44Logo="Assets\\Square44x44Logo.png" AppListEntry="none" />
      <Extensions>
        <uap5:Extension Category="windows.appExecutionAlias" Executable="{CLI_EXE}"
                        EntryPoint="Windows.FullTrustApplication">
          <uap5:AppExecutionAlias desktop4:Subsystem="console">
            <uap5:ExecutionAlias Alias="{CLI_EXE}" />
          </uap5:AppExecutionAlias>
        </uap5:Extension>
      </Extensions>
    </Application>
  </Applications>
</Package>
"""


def icon_files() -> dict[str, int]:
    """File name of each icon and its side in pixels."""
    files = {}
    for name, (side, scales) in ICONS.items():
        for scale in scales:
            file = f"{name}.png" if scale == 100 else f"{name}.scale-{scale}.png"
            files[file] = side * scale // 100
    for side in UNPLATED_SIDES:
        files[f"Square44x44Logo.targetsize-{side}_altform-unplated.png"] = side
    return files


def assemble(app_folder: Path, package: Path, version: str, identity: Identity) -> Path:
    """The folder makeappx packs: the app, the icons and AppxManifest.xml."""
    for exe in (GUI_EXE, CLI_EXE):
        if not (app_folder / exe).is_file():
            raise SystemExit(f"{app_folder} is not the PyInstaller folder (no {exe})")
    import icons

    shutil.copytree(app_folder, package)
    shutil.copy2(ROOT / "LICENSE", package / "LICENSE.txt")
    assets = package / "Assets"
    assets.mkdir()
    files = icon_files()
    rendered = icons.render_pngs(tuple(sorted(set(files.values()))))
    for name, side in files.items():
        (assets / name).write_bytes(rendered[side])
    (package / "AppxManifest.xml").write_text(manifest(version, identity), encoding="utf-8")
    return package


def index_icons(package: Path, makepri: Path) -> None:
    """``resources.pri``: the index Windows uses to pick the icon for the screen scale. Only the
    icons go in (makepri would otherwise index every file of the app)."""
    with tempfile.TemporaryDirectory() as temp:
        only_icons = Path(temp) / "icons"
        shutil.copytree(package / "Assets", only_icons / "Assets")
        shutil.copy(package / "AppxManifest.xml", only_icons)
        config = Path(temp) / "priconfig.xml"
        subprocess.run(
            [str(makepri), "createconfig", "/cf", str(config), "/dq", "pt-BR", "/o"], check=True
        )
        subprocess.run(
            [
                str(makepri),
                "new",
                *("/pr", str(only_icons), "/cf", str(config)),
                *("/mn", str(only_icons / "AppxManifest.xml")),
                *("/of", str(package / "resources.pri"), "/o"),
            ],
            check=True,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Builds the Microsoft Store MSIX from the PyInstaller folder."
    )
    parser.add_argument("app_folder", type=Path)
    parser.add_argument("outdir", type=Path)
    parser.add_argument("--version", required=True, help="X.Y.Z")
    parser.add_argument(
        "--makeappx", type=Path, help="makeappx.exe of the Windows SDK (makepri.exe next to it)"
    )
    parser.add_argument(
        "--folder-only", action="store_true", help="assemble the package folder and stop"
    )
    args = parser.parse_args(argv)
    makeappx: Path | None = args.makeappx
    if makeappx is None and not args.folder_only:
        parser.error("give --makeappx, or --folder-only")
    args.outdir.mkdir(parents=True, exist_ok=True)
    package = args.outdir / "package"
    shutil.rmtree(package, ignore_errors=True)
    assemble(args.app_folder, package, args.version, Identity.from_environment())
    if args.folder_only or makeappx is None:
        sys.stdout.write(f"{package}\n")
        return 0
    index_icons(package, makeappx.with_name("makepri.exe"))
    destination = args.outdir / f"ispbench-{args.version}-windows-x64.msix"
    subprocess.run(
        [str(makeappx), "pack", "/o", "/d", str(package), "/p", str(destination)], check=True
    )
    shutil.rmtree(package)
    sys.stdout.write(f"{destination}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
