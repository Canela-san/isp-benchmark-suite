"""Lucide icons (ISC license, resources/icons/LICENSE), recolored by the theme.

The SVGs draw with ``currentColor``; each icon is rendered once per color, size and screen
density and kept.
"""

from __future__ import annotations

from functools import cache
from importlib import resources

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


@cache
def _source(name: str) -> str:
    item = resources.files("ispbench.gui").joinpath("resources", "icons", f"{name}.svg")
    return item.read_text(encoding="utf-8")


def pixmap(
    name: str, color: str, size: int = 18, *, stroke: float | None = None, full: bool = False
) -> QPixmap:
    """``full``: painted inside too, like a star that is on."""
    return _pixmap(name, color, size, stroke, full, _ratio())


def _ratio() -> float:
    screen = QGuiApplication.primaryScreen()
    return screen.devicePixelRatio() if screen is not None else 1.0


@cache
def _pixmap(
    name: str, color: str, size: int, stroke: float | None, full: bool, ratio: float
) -> QPixmap:
    svg = _source(name).replace("currentColor", color)
    if full:
        svg = svg.replace('fill="none"', f'fill="{color}"', 1)
    if stroke is not None:
        svg = svg.replace('stroke-width="2"', f'stroke-width="{stroke:g}"')
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    side = max(1, round(size * ratio))
    image = QPixmap(side, side)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, side, side))
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image


def icon(name: str, color: str, size: int = 18, *, active: str | None = None) -> QIcon:
    """An icon; ``active`` is the color when the button is checked (the sidebar)."""
    result = QIcon()
    result.addPixmap(pixmap(name, color, size), QIcon.Mode.Normal, QIcon.State.Off)
    if active is not None:
        result.addPixmap(pixmap(name, active, size), QIcon.Mode.Normal, QIcon.State.On)
    return result


@cache
def app_icon() -> QIcon:
    """The app's own icon (assets/brand), not a Lucide one."""
    return QIcon(str(resources.files("ispbench.gui").joinpath("resources", "icon.svg")))


def size(px: int) -> QSize:
    return QSize(px, px)
