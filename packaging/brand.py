"""The brand files, drawn from the icon, the colors and the Instrument Sans font.

Run it after changing the font, the icon or the layout below, and commit what it writes:

    uv run --group brand python packaging/brand.py

It writes:

- ``assets/brand/``: the logo (light and dark), the README banner and the GitHub social preview,
  as SVG with the text turned into outlines (they look the same with or without the font
  installed) and the preview also as PNG, which is what GitHub accepts;
- in the same folder, the buttons and the small icons of the README;
- ``src/ispbench/data/fonts/``: the font cut down to the Latin characters, as WOFF2 for the
  site and the HTML report, and as four static TTF weights for the app (Qt does not apply the
  weight axis of a variable font loaded by the app itself).

The outlines come from Qt, which shapes the text with HarfBuzz: kerning and letter spacing come
out as in a browser. fontTools only cuts and converts the font files.
"""

from __future__ import annotations

import math
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "assets" / "brand"
SOURCE_FONT = BRAND / "fonts" / "InstrumentSans[wdth,wght].ttf"
FONT_LICENSE = BRAND / "fonts" / "OFL.txt"
APP_FONTS = ROOT / "src" / "ispbench" / "data" / "fonts"

YELLOW = "#FFC21A"
INK = "#18223A"
PALE = "#FFE7A3"
SOFT = "#C9CFDB"
WHITE = "#FFFFFF"

EDGE = "#3B4868"
"""Around what is ink-colored, for whoever reads on a dark page."""

ICONS = ROOT / "src" / "ispbench" / "gui" / "resources" / "icons"
ACTIONS = (
    ("linux", "Instalar no Linux", "download", YELLOW, INK),
    ("windows", "Baixar para Windows", "monitor", INK, WHITE),
    ("site", "Conhecer o site", "globe", INK, WHITE),
)
TILES = (
    ("campanhas", "calendar-days", "Campanhas"),
    ("quedas", "unplug", "Quedas"),
    ("microcortes", "zap", "Microcortes"),
    ("cabo", "ethernet-port", "Porta do cabo"),
    ("rede-local", "router", "Rede local"),
    ("dns", "globe", "DNS"),
    ("relatorio", "file-text", "Relatório"),
    ("backup", "save", "Backup"),
    ("privacidade", "lock", "Privacidade"),
)

WORDMARK = "ispbench"
WORDMARK_TRACKING = -0.045
TAGLINE = "Meça e compare a qualidade da sua internet."

# Latin with Portuguese, Spanish and the punctuation and signs the app and the site print.
UNICODES = (
    "U+0020-007E,U+00A0-00FF,U+0131,U+0152-0153,U+02C6,U+02DA,U+02DC,U+2009,U+2011,"
    "U+2013-2014,U+2018-201A,U+201C-201E,U+2022,U+2026,U+202F,U+2030,U+2039-203A,U+20AC,"
    "U+2122,U+2190-2193,U+2212,U+2248,U+2260,U+2264-2265"
)
STATIC_WEIGHTS = {400: "Regular", 500: "Medium", 600: "SemiBold", 700: "Bold"}

UNITS = 1000  # text is shaped at this pixel size and scaled down: no hinting at small sizes


# --- the icon --------------------------------------------------------------------------------


def icon(x: float, y: float, size: float) -> str:
    """The full icon, as drawn in src/ispbench/gui/resources/icon.svg but without the inset."""
    return (
        f'<g transform="translate({_n(x)} {_n(y)}) scale({_n(size / 256, 5)})">'
        f'<rect width="256" height="256" rx="56" fill="{YELLOW}"/>'
        f'<path d="M60 182L106 120L146 150L190 80" fill="none" stroke="{INK}" stroke-width="16"'
        ' stroke-linecap="round" stroke-linejoin="round"/>'
        f'<g fill="{INK}"><circle cx="60" cy="182" r="16"/><circle cx="106" cy="120" r="16"/>'
        '<circle cx="146" cy="150" r="16"/></g>'
        f'<circle cx="190" cy="80" r="20" fill="{YELLOW}" stroke="{INK}" stroke-width="12"/>'
        "</g>"
    )


# --- text as outlines ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Shaped:
    d: str
    width: float
    ascent: float
    descent: float

    def baseline(self, top: float, line_height: float | None = None) -> float:
        """Where the baseline sits in a CSS line box that starts at ``top``."""
        content = self.ascent + self.descent
        box = content if line_height is None else line_height
        return top + (box - content) / 2 + self.ascent

    @property
    def line_height(self) -> float:
        """The height of a line box with ``line-height: normal``."""
        return self.ascent + self.descent


class Typesetter:
    def __init__(self, font_file: Path) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QFontDatabase, QGuiApplication

        self._app = QGuiApplication.instance() or QGuiApplication(["brand"])
        font_id = QFontDatabase.addApplicationFont(str(font_file))
        if font_id < 0:
            raise SystemExit(f"Qt não carregou a fonte {font_file}")
        self.family = QFontDatabase.applicationFontFamilies(font_id)[0]

    def _font(self, weight: int, tracking: float):  # type: ignore[no-untyped-def]
        from PySide6.QtGui import QFont

        font = QFont(self.family)
        font.setPixelSize(UNITS)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        font.setVariableAxis(QFont.Tag("wght"), weight)
        font.setVariableAxis(QFont.Tag("wdth"), 100)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tracking * UNITS)
        return font

    def advance(self, text: str, size: float, weight: int, tracking: float = 0.0) -> float:
        from PySide6.QtGui import QFontMetricsF

        metrics = QFontMetricsF(self._font(weight, tracking))
        return metrics.horizontalAdvance(text) * size / UNITS

    def shape(
        self,
        text: str,
        size: float,
        weight: int,
        tracking: float = 0.0,
        x: float = 0.0,
        y: float = 0.0,
    ) -> Shaped:
        """``text`` as one SVG path, its baseline at ``y`` and its left edge at ``x``."""
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QFontMetricsF, QPainterPath

        font = self._font(weight, tracking)
        metrics = QFontMetricsF(font)
        path = QPainterPath()
        path.addText(QPointF(0, 0), font, text)
        scale = size / UNITS
        parts: list[str] = []
        i = 0
        while i < path.elementCount():
            e = path.elementAt(i)
            if e.isMoveTo():
                if parts:
                    parts.append("Z")
                parts.append(f"M{_n(x + e.x * scale)} {_n(y + e.y * scale)}")
                i += 1
            elif e.isLineTo():
                parts.append(f"L{_n(x + e.x * scale)} {_n(y + e.y * scale)}")
                i += 1
            else:  # a cubic: this element and the next two
                c1, c2 = path.elementAt(i + 1), path.elementAt(i + 2)
                points = [(e.x, e.y), (c1.x, c1.y), (c2.x, c2.y)]
                parts.append(
                    "C"
                    + " ".join(f"{_n(x + px * scale)} {_n(y + py * scale)}" for px, py in points)
                )
                i += 3
        if parts:
            parts.append("Z")
        # CSS adds the letter spacing after the last letter too; the visible width does not.
        width = (metrics.horizontalAdvance(text) - tracking * UNITS) * scale
        return Shaped("".join(parts), width, metrics.ascent() * scale, metrics.descent() * scale)

    def wrap(self, text: str, size: float, weight: int, tracking: float, width: float) -> list[str]:
        lines: list[str] = []
        for word in text.split():
            candidate = f"{lines[-1]} {word}" if lines else word
            if lines and self.advance(candidate, size, weight, tracking) <= width:
                lines[-1] = candidate
            else:
                lines.append(word)
        return lines


def _n(value: float, digits: int = 2) -> str:
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


# --- the week of dots ------------------------------------------------------------------------


def level(day: int, column: int, columns: int) -> float:
    """How good the connection looked at that hour, in the drawings: worse in the evening,
    worse still on the weekend, and a few scattered bad hours."""
    hour = math.floor(column * 24 / columns)
    if 19 <= hour <= 22:
        return 0.22 if day >= 5 else 0.45
    if (day * 5 + column * 3) % 7 == 0:
        return 0.65
    return 1.0


def smoothstep(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


# --- the drawings ----------------------------------------------------------------------------


def _svg(
    width: float,
    height: float,
    title: str,
    body: str,
    out_w: int | None = None,
    out_h: int | None = None,
) -> str:
    size = f' width="{out_w or _n(width)}" height="{out_h or _n(height)}"'
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_n(width)} {_n(height)}"{size}'
        f' role="img" aria-label="{title}">\n<title>{title}</title>\n{body}\n</svg>\n'
    )


def logo(ts: Typesetter, color: str) -> str:
    icon_size, gap, size = 80, 20, 68
    mark = ts.shape(WORDMARK, size, 600, WORDMARK_TRACKING)
    baseline = mark.baseline((icon_size - mark.line_height) / 2)
    mark = ts.shape(WORDMARK, size, 600, WORDMARK_TRACKING, icon_size + gap, baseline)
    width = icon_size + gap + mark.width
    body = icon(0, 0, icon_size) + f'\n<path fill="{color}" d="{mark.d}"/>'
    return _svg(width, icon_size, "ispbench", body)


def banner(ts: Typesetter) -> str:
    """Banner B, "campo de pontos": 1280x320."""
    w, h = 1280, 320
    dots = []
    for row in range(10):
        for col in range(40):
            opacity = round(smoothstep((col - 18) / 21) * level(row % 7, col, 40), 2)
            if opacity > 0:
                dots.append(
                    f'<circle cx="{16 + 32 * col}" cy="{16 + 32 * row}" r="5"'
                    f' fill-opacity="{_n(opacity)}"/>'
                )
    icon_size, gap_x, gap_y = 80, 20, 22
    probe = ts.shape(WORDMARK, 68, 600, WORDMARK_TRACKING)
    tag_probe = ts.shape(TAGLINE, 22, 500)
    row_h = max(icon_size, probe.line_height)
    top = (h - (row_h + gap_y + tag_probe.line_height)) / 2
    mark = ts.shape(
        WORDMARK,
        68,
        600,
        WORDMARK_TRACKING,
        80 + icon_size + gap_x,
        probe.baseline(top + (row_h - probe.line_height) / 2),
    )
    tagline = ts.shape(TAGLINE, 22, 500, 0, 80, tag_probe.baseline(top + row_h + gap_y))
    body = "\n".join(
        [
            f'<rect width="{w}" height="{h}" rx="16" fill="{INK}"/>',
            f'<g fill="{YELLOW}">{"".join(dots)}</g>',
            icon(80, top + (row_h - icon_size) / 2, icon_size),
            f'<path fill="{WHITE}" d="{mark.d}"/>',
            f'<path fill="{SOFT}" d="{tagline.d}"/>',
        ]
    )
    return _svg(w, h, f"ispbench. {TAGLINE}", body)


def _lucide(name: str, x: float, y: float, size: float, color: str) -> str:
    """One of the icons of the app, in any color and place."""
    text = (ICONS / f"{name}.svg").read_text(encoding="utf-8")
    inside = text[text.index(">", text.index("<svg")) + 1 : text.rindex("</svg>")].strip()
    return (
        f'<g transform="translate({_n(x)} {_n(y)}) scale({_n(size / 24, 4)})" fill="none"'
        f' stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        f"{inside}</g>"
    )


def action(ts: Typesetter, text: str, icon_name: str, fill: str, ink: str) -> str:
    """A button for the README, where there is no style sheet."""
    high, edge, size, gap, letters = 52.0, 24.0, 20.0, 10.0, 18.0
    probe = ts.shape(text, letters, 600, -0.01)
    left = edge + size + gap
    said = ts.shape(text, letters, 600, -0.01, left, probe.baseline((high - probe.line_height) / 2))
    wide = left + probe.width + edge
    body = "\n".join([
        f'<rect x="1" y="1" width="{_n(wide - 2)}" height="{_n(high - 2)}" rx="14" fill="{fill}"'
        f' stroke="{EDGE if fill == INK else fill}" stroke-width="2"/>',
        _lucide(icon_name, edge, (high - size) / 2, size, ink),
        f'<path fill="{ink}" d="{said.d}"/>',
    ])  # fmt: skip
    return _svg(wide, high, text, body)


def tile(icon_name: str, about: str) -> str:
    """An icon on an ink square: it reads on a light page and on a dark one."""
    body = (
        f'<rect x="1" y="1" width="42" height="42" rx="12" fill="{INK}" stroke="{EDGE}"'
        f' stroke-width="1.5"/>{_lucide(icon_name, 11, 11, 22, YELLOW)}'
    )
    return _svg(44, 44, about, body)


def social_preview(ts: Typesetter) -> str:
    """GitHub's social preview, 1280x640, drawn on a 1072x536 grid as in the identity board."""
    w, h = 1072, 536
    parts = [f'<rect width="{w}" height="{h}" fill="{INK}"/>']

    icon_size = 48
    probe = ts.shape(WORDMARK, 34, 600, WORDMARK_TRACKING)
    row_h = max(icon_size, probe.line_height)
    parts.append(icon(64, 56 + (row_h - icon_size) / 2, icon_size))
    mark = ts.shape(
        WORDMARK,
        34,
        600,
        WORDMARK_TRACKING,
        64 + icon_size + 14,
        probe.baseline(56 + (row_h - probe.line_height) / 2),
    )
    parts.append(f'<path fill="{WHITE}" d="{mark.d}"/>')

    headline = "Cada ponto é uma medição. Veja o seu dia inteiro."
    size, tracking, line_h = 52, -0.035, 52 * 1.04
    for i, line in enumerate(ts.wrap(headline, size, 600, tracking, 480)):
        probe = ts.shape(line, size, 600, tracking)
        shaped = ts.shape(line, size, 600, tracking, 64, probe.baseline(148 + i * line_h, line_h))
        parts.append(f'<path fill="{WHITE}" d="{shaped.d}"/>')

    footer = "Para Linux e Windows, de código aberto."
    probe = ts.shape(footer, 17, 500)
    shaped = ts.shape(footer, 17, 500, 0, 64, probe.baseline(h - 48 - probe.line_height))
    parts.append(f'<path fill="{PALE}" d="{shaped.d}"/>')

    dots = []
    for day in range(7):
        for col in range(10):
            opacity = level(day, col, 10)
            dots.append(
                f'<circle cx="{614 + 40 * col}" cy="{142 + 40 * day}" r="14"'
                f' fill-opacity="{_n(opacity)}"/>'
            )
    parts.append(f'<g fill="{YELLOW}">{"".join(dots)}</g>')
    route = [
        (614, 342),
        (654, 302),
        (694, 302),
        (734, 262),
        (774, 302),
        (814, 222),
        (854, 222),
        (894, 182),
        (934, 222),
        (974, 142),
    ]
    d = "M" + "L".join(f"{x} {y}" for x, y in route)
    parts.append(
        f'<path d="{d}" fill="none" stroke="{WHITE}" stroke-width="4" stroke-linecap="round"'
        ' stroke-linejoin="round"/>'
    )
    parts.append(
        f'<g fill="{WHITE}">'
        + "".join(f'<circle cx="{x}" cy="{y}" r="10"/>' for x, y in route[:-1])
        + "</g>"
    )
    x, y = route[-1]
    parts.append(
        f'<circle cx="{x}" cy="{y}" r="12" fill="{INK}" stroke="{WHITE}" stroke-width="5"/>'
    )
    return _svg(w, h, f"ispbench. {headline}", "\n".join(parts), 1280, 640)


def render_png(svg_text: str, width: int, height: int) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(QByteArray(svg_text.encode()))
    if not renderer.isValid():
        raise SystemExit("SVG inválido")
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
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
    return bytes(data.data())


# --- the font files --------------------------------------------------------------------------


def _subset(font, flavor: str | None, destination: Path) -> None:  # type: ignore[no-untyped-def]
    from fontTools import subset

    options = subset.Options()
    options.flavor = flavor
    options.layout_features = ["*"]
    options.name_IDs = ["*"]
    options.name_languages = ["*"]
    options.notdef_outline = True
    options.drop_tables += ["DSIG"]
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=subset.parse_unicodes(UNICODES))
    subsetter.subset(font)
    destination.parent.mkdir(parents=True, exist_ok=True)
    font.flavor = flavor
    font.save(destination)


def write_fonts() -> list[Path]:
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer

    written = []
    web = APP_FONTS / "instrument-sans.woff2"
    font = instancer.instantiateVariableFont(TTFont(SOURCE_FONT), {"wdth": 100, "wght": (400, 700)})
    _subset(font, "woff2", web)
    written.append(web)
    for weight, style in STATIC_WEIGHTS.items():
        static = instancer.instantiateVariableFont(
            TTFont(SOURCE_FONT), {"wdth": 100, "wght": weight}, updateFontNames=True
        )
        target = APP_FONTS / f"InstrumentSans-{style}.ttf"
        _subset(static, None, target)
        written.append(target)
    shutil.copy2(FONT_LICENSE, APP_FONTS / "OFL.txt")
    written.append(APP_FONTS / "OFL.txt")
    return written


def main() -> None:
    written = write_fonts()
    ts = Typesetter(SOURCE_FONT)
    files = {
        "logo.svg": logo(ts, INK),
        "logo-dark.svg": logo(ts, WHITE),
        "banner.svg": banner(ts),
        "social-preview.svg": social_preview(ts),
    }
    files |= {f"button-{name}.svg": action(ts, *rest) for name, *rest in ACTIONS}
    files |= {f"tile-{name}.svg": tile(icon_name, about) for name, icon_name, about in TILES}
    for name, text in files.items():
        (BRAND / name).write_text(text, encoding="utf-8")
        written.append(BRAND / name)
    (BRAND / "social-preview.png").write_bytes(render_png(files["social-preview.svg"], 1280, 640))
    (BRAND / "banner.png").write_bytes(render_png(files["banner.svg"], 2560, 640))
    written += [BRAND / "social-preview.png", BRAND / "banner.png"]
    for path in written:
        print(f"{path.relative_to(ROOT)}  {path.stat().st_size / 1024:.1f} KiB")


if __name__ == "__main__":
    main()
