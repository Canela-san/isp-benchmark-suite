"""The app icon in the sizes and formats each system asks for, drawn from the one SVG.

Rendering uses Qt (QtSvg), already in the build environment: no extra tool. The ICO file of the
Windows executables is written by hand (PNG entries, read by Windows Vista and newer).
"""

from __future__ import annotations

import os
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "src" / "ispbench" / "gui" / "resources" / "icon.svg"
SMALL_SVG = SVG.with_name("icon-small.svg")
"""Thicker line and no ring, drawn for 24 px and below, where the full icon turns to mush."""
SMALL_MAX = 24
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def render_pngs(sizes: tuple[int, ...], svg: Path | None = None) -> dict[int, bytes]:
    """PNG bytes of the icon, square, for each size in pixels. Without ``svg``, the small
    drawing is used up to 24 px and the full one above."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    _app = QGuiApplication.instance() or QGuiApplication(["icons"])
    renderers = {}
    for path in {svg or SVG, svg or SMALL_SVG}:
        renderers[path] = QSvgRenderer(str(path))
        if not renderers[path].isValid():
            raise SystemExit(f"SVG inválido: {path}")
    result = {}
    for size in sizes:
        renderer = renderers[svg or (SMALL_SVG if size <= SMALL_MAX else SVG)]
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter)
        painter.end()
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        buffer.close()
        result[size] = bytes(data.data())
    return result


def ico_bytes(pngs: dict[int, bytes]) -> bytes:
    """An ICO file with one PNG entry per size."""
    sizes = sorted(pngs)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = len(header) + 16 * len(sizes)
    entries, images = b"", b""
    for size in sizes:
        data = pngs[size]
        side = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        images += data
        offset += len(data)
    return header + entries + images


def write_ico(destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(ico_bytes(render_pngs(ICO_SIZES)))
    return destination
