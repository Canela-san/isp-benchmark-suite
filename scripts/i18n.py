"""The texts to translate, read from the code (docs/adr/0013-traducoes.md).

    uv run python scripts/i18n.py           # lists what is missing or left over in each catalog
    uv run python scripts/i18n.py --update  # adds the missing texts (empty) and drops the old ones

Every literal inside ``tr(...)``, ``trn(...)`` and ``N_(...)`` is a text, and so is every one in
``_(...)`` and ``_n(...)`` of the report template, and the use labels of
``data/thresholds.toml``, which the app shows translated.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "ispbench"
LOCALE = PACKAGE / "data" / "locale"
MARKERS = {"tr", "trn", "N_"}
_STRING = r"""("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')"""
TEMPLATE = re.compile(rf"\b_n?\(\s*{_STRING}(?:\s*,\s*{_STRING})?")
"""``_("...")`` and ``_n("...", "...", n)`` in the templates of the reports."""
PLACEHOLDER = re.compile(r"\{(\w*)\}")


def helps(tree: ast.Module) -> Iterator[tuple[str, int]]:
    """The help of the terminal: every ``help="..."`` and the docstring of each command."""
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "help":
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                yield node.value.value, node.value.lineno
        elif (
            isinstance(node, ast.FunctionDef)
            and any(
                isinstance(d, ast.Call)
                and isinstance(d.func, ast.Attribute)
                and d.func.attr in ("command", "callback")
                for d in node.decorator_list
            )
            and (text := ast.get_docstring(node))
        ):
            yield text, node.lineno


def texts() -> dict[str, str]:
    """Every text and where it first appears (``path:line``)."""
    found: dict[str, str] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else None
            if name not in MARKERS:
                continue
            literals = node.args[:2] if name == "trn" else node.args[:1]
            for argument in literals:
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    where = f"{path.relative_to(ROOT)}:{node.lineno}"
                    found.setdefault(argument.value, where)
        if path.parent.name == "cli":
            for text, line in helps(tree):
                found.setdefault(text, f"{path.relative_to(ROOT)}:{line}")
    for path in sorted(PACKAGE.rglob("*.j2")):
        source = path.read_text(encoding="utf-8")
        for match in TEMPLATE.finditer(source):
            where = f"{path.relative_to(ROOT)}:{source.count(chr(10), 0, match.start()) + 1}"
            for literal in match.groups():
                if literal:
                    found.setdefault(ast.literal_eval(literal), where)
    thresholds = tomllib.loads((PACKAGE / "data" / "thresholds.toml").read_text("utf-8"))
    for group in ("use", "game", "call"):
        for rule in thresholds.get(group, []):
            found.setdefault(str(rule["label"]), "src/ispbench/data/thresholds.toml")
    targets = tomllib.loads((PACKAGE / "data" / "targets.toml").read_text("utf-8"))
    for target in targets.get("target", []):
        found.setdefault(str(target["label"]), "src/ispbench/data/targets.toml")
    return found


def placeholders(text: str) -> set[str]:
    return set(PLACEHOLDER.findall(text))


def check(code: str) -> tuple[list[str], list[str], list[str]]:
    """Missing, left over, and translations whose ``{placeholders}`` differ."""
    catalog = json.loads((LOCALE / f"{code}.json").read_text(encoding="utf-8"))
    wanted = texts()
    missing = [t for t in wanted if not catalog.get(t)]
    extra = [t for t in catalog if t not in wanted]
    wrong = [t for t, v in catalog.items() if v and placeholders(t) != placeholders(v)]
    return missing, extra, wrong


def update(code: str) -> None:
    path = LOCALE / f"{code}.json"
    catalog = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    wanted = texts()
    merged = {text: catalog.get(text, "") for text in sorted(wanted, key=str.casefold)}
    path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()
    status = 0
    for path in sorted(LOCALE.glob("*.json")):
        code = path.stem
        if args.update:
            update(code)
        missing, extra, wrong = check(code)
        print(
            f"{code}: {len(missing)} sem tradução, {len(extra)} sobrando, {len(wrong)} com campos"
        )
        for text in missing[:40]:
            print(f"  falta: {text!r}")
        for text in wrong:
            print(f"  campos diferentes: {text!r}")
        status |= bool(missing or wrong)
    return status


if __name__ == "__main__":
    sys.exit(main())
