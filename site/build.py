"""The project site: https://canela-san.github.io/isp-benchmark-suite/

    uv run --group site python site/build.py OUTDIR

writes the home page, the methodology and privacy pages (from docs/), the JSON Schema of the
exported runs and the static files into OUTDIR. ``.github/workflows/apt.yml`` runs it on top of
the APT repository, so one Pages site serves both: the install commands keep working and the
home page replaces the bare repository page.

The site loads nothing from other servers: no fonts, scripts or counters from third parties.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import unicodedata
from pathlib import Path

import markdown
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "packaging" / "linux"))
sys.path.insert(0, str(ROOT / "src"))

import apt_repo  # noqa: E402

from ispbench import METHOD_VERSION, __version__  # noqa: E402

REPOSITORY = "https://github.com/Canela-san/isp-benchmark-suite"
RELEASES = f"{REPOSITORY}/releases/latest"
WINDOWS_SETUP = f"{RELEASES}/download/ispbench-windows-x64-setup.exe"
SITE = "https://canela-san.github.io/isp-benchmark-suite/"
FONT = ROOT / "src" / "ispbench" / "data" / "fonts" / "instrument-sans.woff2"
SOCIAL_PREVIEW = ROOT / "assets" / "brand" / "social-preview.png"
SCREENS = ROOT / "assets" / "screens"
"""Drawn by ``scripts/screens.py``. The software centers of Linux show them from here too."""


def _level(day: int, column: int, columns: int) -> float:
    """The made-up week of the identity: evenings fade, weekends more."""
    hour = (column * 24) // columns
    if 19 <= hour <= 22:
        return 0.22 if day >= 5 else 0.45
    if (day * 5 + column * 3) % 7 == 0:
        return 0.65
    return 1.0


def week(columns: int = 12) -> list[list[float]]:
    return [[_level(day, column, columns) for column in range(columns)] for day in range(7)]


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


PAGES = ("metodologia", "privacidade")
"""``docs/NAME.md`` becomes ``/NAME/``."""


def document(name: str) -> tuple[str, Markup, list[tuple[str, str]]]:
    source = (ROOT / "docs" / f"{name}.md").read_text(encoding="utf-8")
    title, _, body = source.partition("\n")
    converter = markdown.Markdown(
        extensions=["tables", "toc", "sane_lists"],
        extension_configs={"toc": {"slugify": lambda value, _sep: _slug(value)}},
    )
    html = converter.convert(body)
    # ../schemas/ works from both places: docs/ in the repository, metodologia/ on the site.
    sections = [
        (str(item["id"]), str(item["name"]))
        for item in getattr(converter, "toc_tokens", [])
        if item.get("level") == 2
    ]
    return title.removeprefix("# ").strip(), Markup(html), sections  # noqa: S704 - our own docs


def build(outdir: Path) -> None:
    env = Environment(
        loader=FileSystemLoader(HERE / "templates"),
        autoescape=select_autoescape(default=True),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    common = {
        "version": __version__,
        "method_version": METHOD_VERSION,
        "repository": REPOSITORY,
        "site": SITE,
        "releases": RELEASES,
        "windows_setup": WINDOWS_SETUP,
        "commands": apt_repo.install_commands(),
    }
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "index.html").write_text(
        env.get_template("index.html.j2").render(root="./", week=week(), **common),
        encoding="utf-8",
    )
    for name in PAGES:
        title, body, sections = document(name)
        page = outdir / name / "index.html"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(
            env.get_template("page.html.j2").render(
                root="../", title=title, body=body, sections=sections, **common
            ),
            encoding="utf-8",
        )
    schemas = outdir / "schemas"
    schemas.mkdir(exist_ok=True)
    shutil.copyfile(
        ROOT / "src" / "ispbench" / "data" / "run.v1.schema.json", schemas / "run.v1.schema.json"
    )
    for item in (HERE / "static").iterdir():
        shutil.copyfile(item, outdir / item.name)
    (outdir / "fonts").mkdir(exist_ok=True)
    shutil.copyfile(FONT, outdir / "fonts" / FONT.name)
    shutil.copyfile(ROOT / "assets" / "brand" / "fonts" / "OFL.txt", outdir / "fonts" / "OFL.txt")
    shutil.copyfile(SOCIAL_PREVIEW, outdir / SOCIAL_PREVIEW.name)
    (outdir / "screens").mkdir(exist_ok=True)
    for picture in SCREENS.glob("*.webp"):
        shutil.copyfile(picture, outdir / "screens" / picture.name)
    (outdir / ".nojekyll").write_text("")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Builds the ISP Bench site.")
    parser.add_argument("outdir", type=Path)
    args = parser.parse_args(argv)
    build(args.outdir)
    print(f"Site em {args.outdir}")  # noqa: T201 - a build script
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
