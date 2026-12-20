"""The Windows installer: the same PyInstaller folder in a setup program made with Inno Setup.

    python packaging/windows/setup.py APP_FOLDER OUTDIR --version 0.2.0 --iscc PATH
    python packaging/windows/setup.py APP_FOLDER OUTDIR --version 0.2.0 --images-only

The Store MSIX only installs with Microsoft's signature, that is, from the Store. This installer
works straight from the release page (ADR 0014):

- for the current user, without administrator rights, in ``%LOCALAPPDATA%\\Programs\\ISP Bench``;
- Start menu shortcut, optional desktop shortcut, ``ispbench`` on the user's PATH;
- in Portuguese or English, following Windows; an uninstaller in Settings > Apps.

The wizard pictures follow the identity (assets/brand): the ink panel with the banner's dots.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))

import icons  # noqa: E402

SCRIPT = Path(__file__).with_name("ispbench.iss")
FONT = ROOT / "src" / "ispbench" / "data" / "fonts" / "InstrumentSans-SemiBold.ttf"
INK = "#18223A"
YELLOW = "#FFC21A"
LARGE = ((164, 314), (246, 471), (328, 628))
"""The welcome page's side picture at 100, 150 and 200 % (Inno Setup picks the closest)."""
SMALL = ((55, 55), (83, 83), (110, 110))
"""The corner picture of the other pages."""


def _qt() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.instance() is None:
        _app = QGuiApplication(["setup"])
        globals()["_app"] = _app  # keep it alive


def _save(image: object, path: Path) -> Path:
    from PySide6.QtGui import QImage

    assert isinstance(image, QImage)  # noqa: S101
    # 24-bit BMP (the extension picks the format): what every Inno Setup version reads.
    if not image.convertToFormat(QImage.Format.Format_RGB888).save(str(path)):
        raise SystemExit(f"não consegui gravar {path}")
    return path


def large_picture(width: int, height: int, path: Path) -> Path:
    """Ink, the icon and the name at the top, the banner's dots rising from the bottom right."""
    _qt()
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    scale = width / LARGE[0][0]
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(INK))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    step = 15.0 * scale
    radius = 2.3 * scale
    painter.setPen(Qt.PenStyle.NoPen)
    cols = int(width // step) + 1
    rows = int(height // step) + 1
    for c in range(cols):
        for r in range(rows):
            x = step / 2 + c * step
            y = step / 2 + r * step
            fade = (x / width) * 0.55 + (y / height) * 0.95 - 0.62
            fade = max(0.0, min(1.0, fade / 0.75))
            fade = fade * fade * (3 - 2 * fade)
            level = 0.35 if (r * 5 + c * 3) % 7 == 0 else (0.6 if (r + c) % 5 == 0 else 1.0)
            alpha = 0.85 * fade * level
            if alpha <= 0.03:
                continue
            color = QColor(YELLOW)
            color.setAlphaF(alpha)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(x, y), radius, radius)

    side = 42 * scale
    margin = 22 * scale
    QSvgRenderer(str(icons.SVG)).render(painter, QRectF(margin, margin, side, side))
    family = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(FONT)))
    font = QFont(family[0] if family else "Segoe UI")
    font.setPixelSize(round(22 * scale))
    font.setWeight(QFont.Weight.DemiBold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -0.8 * scale)
    painter.setFont(font)
    painter.setPen(QColor("#FFFFFF"))
    painter.drawText(
        QRectF(margin, margin + side + 12 * scale, width - 2 * margin, 30 * scale),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        "ispbench",
    )
    painter.end()
    return _save(image, path)


def small_picture(width: int, height: int, path: Path) -> Path:
    """The icon, on the white of the wizard's top band."""
    _qt()
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    side = min(width, height) * 0.82
    QSvgRenderer(str(icons.SVG)).render(
        painter, QRectF((width - side) / 2, (height - side) / 2, side, side)
    )
    painter.end()
    return _save(image, path)


def pictures(folder: Path) -> tuple[list[Path], list[Path], Path]:
    folder.mkdir(parents=True, exist_ok=True)
    large = [large_picture(w, h, folder / f"wizard-{w}x{h}.bmp") for w, h in LARGE]
    small = [small_picture(w, h, folder / f"wizard-small-{w}x{h}.bmp") for w, h in SMALL]
    ico = icons.write_ico(folder / "setup.ico")
    return large, small, ico


def build(app_folder: Path, outdir: Path, version: str, iscc: Path) -> Path:
    if (
        not (app_folder / "ispbench-gui.exe").is_file()
        or not (app_folder / "ispbench.exe").is_file()
    ):
        raise SystemExit(f"{app_folder} não tem ispbench.exe e ispbench-gui.exe")
    work = outdir / "setup-work"
    large, small, ico = pictures(work)
    outdir.mkdir(parents=True, exist_ok=True)
    command = [
        str(iscc),
        "/Q",
        f"/DAppVersion={version}",
        f"/DSourceDir={app_folder}",
        f"/DOutputDir={outdir}",
        f"/DIconFile={ico}",
        f"/DWizardImages={','.join(map(str, large))}",
        f"/DWizardSmallImages={','.join(map(str, small))}",
        str(SCRIPT),
    ]
    subprocess.run(command, check=True)
    setup = outdir / "ispbench-windows-x64-setup.exe"
    if not setup.is_file():
        raise SystemExit(f"o Inno Setup não gerou {setup}")
    return setup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Builds the ISP Bench installer for Windows.")
    parser.add_argument("app_folder", type=Path, help="OUTDIR/dist/ispbench of packaging/build.sh")
    parser.add_argument("outdir", type=Path)
    parser.add_argument("--version", required=True, help="X.Y.Z")
    parser.add_argument("--iscc", type=Path, help="ISCC.exe, the Inno Setup compiler")
    parser.add_argument(
        "--images-only", action="store_true", help="only draw the wizard pictures into OUTDIR"
    )
    args = parser.parse_args(argv)
    if args.images_only:
        large, small, ico = pictures(args.outdir)
        sys.stdout.write("\n".join(map(str, [*large, *small, ico])) + "\n")
        return 0
    if args.iscc is None:
        parser.error("--iscc is required to build the installer")
    setup = build(args.app_folder.resolve(), args.outdir.resolve(), args.version, args.iscc)
    sys.stdout.write(f"{setup}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
