"""The packaging scripts agree with the app and with the README (names, ids, addresses)."""

from __future__ import annotations

import sys
from pathlib import Path
from xml.dom import minidom  # our own generated XML, not untrusted input

import pytest

import ispbench

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(ROOT / "packaging" / "linux"),
    str(ROOT / "packaging" / "windows"),
    str(ROOT / "packaging" / "pyinstaller"),
]

import apt_repo  # noqa: E402
import deb  # noqa: E402
import msix  # noqa: E402
import trim  # noqa: E402


def test_app_id_is_the_same_everywhere() -> None:
    assert deb.APP_ID == ispbench.APP_ID
    assert f"Icon={ispbench.APP_ID}" in deb.desktop_entry()
    assert f"<id>{ispbench.APP_ID}</id>" in deb.metainfo("0.1.0", deb.dt.date(2026, 12, 17))


def test_readme_has_the_install_commands_the_repository_serves() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for command in apt_repo.install_commands():
        assert command in readme


def test_apt_source_points_at_the_keyring_the_package_installs() -> None:
    source = deb.apt_source()
    assert f"URIs: {deb.REPO_URL}\n" in source
    assert f"Signed-By: {deb.KEYRING_FILE}\n" in source


def test_control_file_is_well_formed() -> None:
    control = deb.control("0.1.0", 1234)
    assert control.startswith("Package: ispbench\nVersion: 0.1.0\n")
    assert "Installed-Size: 1234\n" in control
    # every continuation line of the description starts with a space
    description = control.split("Description: ", 1)[1].rstrip("\n").split("\n")
    assert all(line.startswith(" ") for line in description[1:])


def test_metainfo_and_manifest_are_valid_xml() -> None:
    minidom.parseString(deb.metainfo("0.1.0+git3.gabc", deb.dt.date(2026, 12, 17)))  # noqa: S318
    manifest = minidom.parseString(msix.manifest("0.1.0", msix.Identity()))  # noqa: S318
    aliases = {
        a.getAttribute("Alias") for a in manifest.getElementsByTagName("uap5:ExecutionAlias")
    }
    assert aliases == {msix.CLI_EXE, msix.GUI_EXE}


def test_store_version_has_four_numbers() -> None:
    assert msix.four_part_version("0.1.0") == "0.1.0.0"
    assert msix.four_part_version("v1.2.3") == "1.2.3.0"
    with pytest.raises(SystemExit):
        msix.four_part_version("0.1.0+git3")


def test_store_identity_needs_all_three_values(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ISPBENCH_STORE_NAME",
        "ISPBENCH_STORE_PUBLISHER",
        "ISPBENCH_STORE_PUBLISHER_DISPLAY",
    ):
        monkeypatch.delenv(name, raising=False)
    assert msix.Identity.from_environment() == msix.Identity()
    monkeypatch.setenv("ISPBENCH_STORE_NAME", "Publisher.ISPBench")
    with pytest.raises(SystemExit):
        msix.Identity.from_environment()


@pytest.mark.parametrize(
    ("destination", "removed"),
    [
        ("PySide6/Qt/plugins/platforms/libqvnc.so", True),
        ("PySide6/Qt/plugins/platforms/libqxcb.so", False),
        ("PySide6/Qt/plugins/platforms/libqwayland.so", False),
        ("PySide6/Qt/plugins/platformthemes/libqgtk3.so", True),
        ("PySide6/Qt/plugins/imageformats/libqsvg.so", False),
        ("PySide6/Qt/plugins/imageformats/libqjpeg.so", True),
        ("libQt6Network.so.6", True),
        ("libgtk-3.so.0", True),
        ("libQt6Gui.so.6", False),
        ("libxkbcommon.so.0", False),
    ],
)
def test_trim_keeps_what_the_window_needs(destination: str, removed: bool) -> None:
    assert trim.left_out(destination) is removed
